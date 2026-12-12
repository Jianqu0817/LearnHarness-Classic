import test from 'node:test'
import assert from 'node:assert/strict'
import {School} from '../src/school.ts'
import {dueCards, fresh, validate} from '../src/library.ts'
import {preview} from '../dev/preview.ts'

function device() {
  const memory = {data:null,materials:[]}
  const operations = []
  const calls = []
  let implementation = preview
  const phone = async (op, args, delta) => {
    operations.push(op)
    if (op === 'library.load') return structuredClone(memory)
    if (op === 'library.save') { memory.data = JSON.parse(JSON.stringify(args.data)); return true }
    if (op === 'model.complete') calls.push(args)
    return implementation(op,args,delta)
  }
  return {memory,operations,calls,phone,replace:fn=>{implementation=fn}}
}
async function enter(d) {
  const app = new School(d.phone)
  await app.boot()
  app.editDraft({input:{topic:'剩余价值率与利润率'}, online:false})
  await app.classroom.start()
  return app
}

test('one charge per generated segment; free navigation, excerpt thread and return', async () => {
  const d = device()
  const app = await enter(d)
  assert.equal(app.state.error, undefined)
  assert.deepEqual(d.calls.map(c=>c.tool.name), ['design_lesson','teach_pages'])
  assert.equal(app.current.lesson.steps.length,2)
  app.classroom.turn(app.current,1)
  app.classroom.turn(app.current,0)
  app.classroom.turn(app.current,1)
  assert.equal(d.calls.length,2)
  const before = structuredClone(app.current.lesson)
  app.classroom.openSide(app.current,'分母')
  const id=app.current.id
  const threadId=app.route.threadId
  await app.classroom.perform(id,{kind:'chat',threadId,text:'原料是怎么转移价值的？'})
  assert.equal(app.current.threads[0].messages.length,2)
  assert.deepEqual(app.current.lesson,before)
  assert.equal(d.calls.length,3)
  app.back()
  assert.equal(app.current.cursor,1)
  assert.equal(app.route.name,'classroom')
  assert.equal(d.operations.includes('search'),false)
  await app.flush()
  assert.deepEqual(validate(d.memory),d.memory.data)
})

test('loss after plan or partial reply: no implicit replay, draft and partial survive reboot',async () => {
  const d=device()
  d.replace(async (op,args,delta) => {
    if (op==='model.complete' && args.tool.name==='teach_pages') {
      assert.equal(d.memory.data.courses[0].job.kind,'next')
      delta('{"pages":[{"title":"看分母","say":"先别急着计算')
      throw Error('网络中断')
    }
    return preview(op,args)
  })
  const first=await enter(d)
  await first.flush()
  assert.ok(first.current.lesson)
  assert.equal(first.current.lesson.steps.length,0)
  const app = new School(d.phone)
  await app.boot()
  assert.equal(app.route.name,'classroom')
  assert.match(app.current.job.partial,/先别急着计算/)
  assert.equal(d.calls.length,2)
  d.replace(preview)
  await app.classroom.perform(app.current.id,app.current.job)
  assert.equal(d.calls.length,3)
  assert.equal(d.calls[2].tool.name,'teach_pages')
  app.classroom.turn(app.current,1)
  app.amend(app.current.id,{answer:'预付资本包括'})
  await app.flush()
  const restored = new School(d.phone)
  await restored.boot()
  assert.equal(restored.current.answer,'预付资本包括')
  assert.equal(restored.current.cursor,1)
  assert.equal(d.calls.length,3)
})

test('manual finish is free, independent assessment and the next due date are recorded once',async () => {
  const d=device()
  const app=await enter(d)
  const id=app.current.id
  app.classroom.finish(app.current,'manual',true)
  assert.equal(app.data.prefs.grading,'manual')
  assert.equal(app.data.profile.knowledge.length,0)
  assert.equal(d.calls.length,2)
  await app.classroom.perform(id,{kind:'assess'})
  assert.equal(app.current.lesson.report.status,'tentative')
  assert.equal(app.data.profile.knowledge.length,1)
  assert.equal(dueCards(app.data).length,0)
  const due=app.data.profile.reviews[0].due
  assert.equal(dueCards(app.data,due-1).length,0)
  assert.equal(dueCards(app.data,due).length,1)
  await app.flush()
  validate(d.memory)
  assert.equal(d.calls.at(-1).tool.name,'assess_lesson')
  assert.equal(d.calls.length,3)
})

test('offline backup validation and restore require an explicit retest before generation',async () => {
  const d=device()
  const original=await enter(d)
  await original.flush()
  const backup=structuredClone(d.memory)
  const invalid=structuredClone(backup)
  invalid.data.courses[0].attachments=[{id:crypto.randomUUID(),from:2,to:3}]
  assert.throws(()=>validate(invalid),/材料/)
  const forged = structuredClone(backup)
  forged.data.courses[0].lesson.report={
    summary:'只是自述',status:'mastered',reason:'说懂了',solo:'关联',icap:'生成',friction:'',
    nextTopic:'复习',review:{front:'问题',back:'答案'},
  }
  assert.throws(()=>validate(forged),/独立作答/)
  d.memory.data=fresh()
  const phone=async (op,args)=>{
    if(op==='config.get')return {ready:false}
    if(op==='backup.inspect')return {...backup,count:0,bytes:0,version:1}
    if(op==='backup.restore')return backup
    return d.phone(op,args)
  }
  const restored=new School(phone)
  await restored.boot()
  assert.equal(restored.route.name,'model')
  await restored.inspect()
  assert.equal(restored.data.courses.length,0)
  await restored.restore(true)
  assert.equal(restored.connected,false)
  assert.equal(restored.canEnter,true)
  restored.openCourse(restored.data.courses[0])
  restored.classroom.turn(restored.current,1)
  await restored.classroom.perform(restored.current.id,{kind:'hint'})
  assert.equal(restored.route.name,'model')
  assert.equal(d.calls.length,2)
  restored.back()
  assert.equal(restored.current.cursor,1)
  await restored.flush()
  assert.doesNotMatch(JSON.stringify(d.memory),/apiKey|baseUrl|searchKey|preview\.invalid/)
})

test('interrupted photo text survives separately and never overwrites a checked transcription', async () => {
  const d = device()
  const photo = {id:crypto.randomUUID(),title:'小题.jpg',kind:'image',size:32000,pages:1}
  d.memory.materials.push(photo)
  d.replace(async (op,args,delta) => {
    if (op !== 'model.complete') return preview(op,args)
    assert.equal(args.slot,'vision')
    delta('只读到一半')
    throw Error('连接中断')
  })
  const app = new School(d.phone)
  await app.boot()
  app.note(photo.id,1,'核对过的完整题目')
  app.openFile(photo)
  await app.recognize(photo,1)
  await app.flush()
  const again = new School(d.phone)
  await again.boot()
  assert.equal(again.route.name,'reader')
  assert.equal(again.data.notes[photo.id+':1'],'核对过的完整题目')
  assert.equal(again.data.imageDrafts[photo.id+':1'],'只读到一半')
  assert.equal(d.calls.length,1)
})
