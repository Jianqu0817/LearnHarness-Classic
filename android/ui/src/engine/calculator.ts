import {
  derivative, format, isConstantNode, isFunctionNode, isOperatorNode, isParenthesisNode,
  isSymbolNode, parse, simplify,
} from 'mathjs/number'

export type Calculation = 'value' | 'simplify' | 'derivative'

const functions = new Set(['sqrt', 'sin', 'cos', 'tan', 'log', 'exp', 'abs'])
const operators = new Set(['+', '-', '*', '/', '^'])

export function calculate(expression: string, operation: Calculation): string {
  const input = expression.normalize('NFKC').trim().replace(/×/g, '*').replace(/÷/g, '/').replace(/−/g, '-').replace(/π/g, 'pi')
  if (input.length > 120 || !/^[a-z0-9 .()+*/^-]+$/.test(input)) throw Error('请用数字、括号和常用数学符号。')
  let tree
  try { tree = parse(input) } catch { throw Error('请检查括号、运算符和数字。') }
  let count = 0
  tree.traverse((node, path, parent) => {
    if (++count > 32) throw Error('算式太长，请分步计算。')
    if (isConstantNode(node) && Number.isFinite(node.value)) return
    if (isParenthesisNode(node)) return
    if (isOperatorNode(node) && operators.has(node.op)) return
    if (isFunctionNode(node) && isSymbolNode(node.fn) && functions.has(node.fn.name) && node.args.length === 1) return
    if (isSymbolNode(node)) {
      if (path === 'fn' && isFunctionNode(parent) && functions.has(node.name)) return
      if (node.name === 'pi' || node.name === 'e' || node.name === 'x' && operation !== 'value') return
    }
    throw Error('仅支持实数计算，化简或求导时可使用变量 x。')
  })
  if (operation === 'value') {
    const value = tree.evaluate()
    if (!Number.isFinite(value)) throw Error('结果不是有限实数，请检查定义域。')
    return format(value, {precision: 14})
  }
  const result = operation === 'derivative' ? derivative(tree, 'x') : simplify(tree)
  return result.toString()
}
