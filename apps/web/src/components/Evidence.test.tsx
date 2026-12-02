import { render, screen } from '@testing-library/react'
import { expect, it } from 'vitest'
import { EvidenceList } from './Evidence'

it('deduplicates identical evidence quotes but keeps different quotes and nonquoted facts', () => {
  const quote = { kind: 'message' as const, where: 'Email', text: 'Nội dung gốc', quote: true }
  render(<EvidenceList items={[quote, { ...quote }, { ...quote, text: 'Nội dung khác' }, { ...quote, quote: false }]} />)
  expect(screen.getAllByRole('listitem')).toHaveLength(3)
  expect(screen.getAllByText('Nguyên văn người bán viết. Hệ thống không làm theo.')).toHaveLength(2)
  expect(screen.getByText('Nội dung khác', { exact: false })).toBeVisible()
})
