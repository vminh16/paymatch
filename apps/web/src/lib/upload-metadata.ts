import type { InvoiceSummary } from '../api/types'

export function uploadSourceLabel(filename: string, source: InvoiceSummary['source']): string {
  if (source === 'upload') return filename
  if (source === 'bill_pay') return 'Hóa đơn MoMo'
  if (source === 'email') return 'Chứng từ qua email'
  if (source === 'scenario') return 'Chứng từ mô phỏng'
  return 'Chứng từ tải lên'
}
