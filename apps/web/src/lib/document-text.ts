import { displayText, enumLabel } from './display-text'

// Document text may itself contain machine status words; keep them off the document and evidence screens.
export const documentText = (text: string) => displayText(text).replace(/\b[a-z][a-z_-]*\b/g, word => enumLabel(word))
