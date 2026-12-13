/** No provider URL or credentials enter a lesson or a backup. Images are local IDs. */
export interface ModelRequest {
  slot: 'main' | 'strong' | 'cheap' | 'vision'
  system: string
  messages: {role: 'user' | 'assistant'; text: string; image?: string}[]
  tool?: {name: string; description: string; schema: Record<string, unknown>}
  maxTokens?: number
}

export interface ModelReply {
  text: string
  call?: {name: string; args: Record<string, unknown>}
}

export interface SearchHit {
  title: string
  url: string
  excerpt: string
  date?: string
  kind: 'abstract' | 'snippet' | 'full'
}

export interface EnginePorts {
  contextTokens?: number
  onCompact?: () => void
  complete(request: ModelRequest): Promise<ModelReply>
  search(query: string): Promise<SearchHit[]>
}
