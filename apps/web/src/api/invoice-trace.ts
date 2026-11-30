export type InvoiceTraceData = {
  items: {
    at: string
    actor: string
    description: string
    investigation?: { number: number; replaced: boolean } | null
    evidence: { source: string; document: string; facts: string[]; amount_vnd: number | null }
  }[]
}
