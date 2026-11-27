import { fireEvent, render, screen, within } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import App from './App'
import { initConsole } from './sandbox/core'
import { seedState } from './sandbox/seed'

beforeEach(() => {
  sessionStorage.clear()
  initConsole(seedState)
})

const signInAs = async (name: string) => {
  fireEvent.click(screen.getByRole('button', { name: `Đăng nhập là ${name}` }))
  return within(await screen.findByRole('navigation', { name: 'Console' }))
}
const OPERATOR = 'Phạm Thu An'
const CHECKER = 'Đỗ Văn Bình'

describe('console with two demo accounts', () => {
  it('offers exactly two accounts: the operator and the second-pair-of-eyes checker', () => {
    render(<App />)
    expect(screen.getAllByRole('button', { name: /^Đăng nhập là / })).toHaveLength(2)
  })

  it('the operator works across risk, support and the bot team', async () => {
    render(<App />)
    const nav = await signInAs(OPERATOR)
    for (const page of ['Sự cố', 'Lỗi bot', 'Ngắt khẩn cấp', 'Tra bằng chứng', 'Đội bot']) expect(nav.getByRole('button', { name: new RegExp(`^${page}`) })).toBeInTheDocument()
  })

  it('the operator waits for the checker on what they proposed', async () => {
    render(<App />)
    const nav = await signInAs(OPERATOR)
    expect(screen.getByText(/2 đề xuất của bạn đang chờ một trưởng nhóm khác duyệt/)).toBeInTheDocument()
    fireEvent.click(nav.getByRole('button', { name: /^Ngắt khẩn cấp/ }))
    expect(screen.getByText('Chờ một trưởng nhóm khác duyệt')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Duyệt gỡ' })).toBeNull()
  })

  it('the checker is asked to approve what the operator proposed', async () => {
    render(<App />)
    const nav = await signInAs(CHECKER)
    expect(screen.getByText(/^Gỡ ngắt khẩn cấp:/)).toBeInTheDocument()
    expect(screen.getByText('Chặn cứng trong case_031')).toBeInTheDocument()
    expect(nav.queryByRole('button', { name: 'Đội bot' })).toBeNull()
  })

  it('the bot team puts the bots that need a look first', async () => {
    render(<App />)
    const nav = await signInAs(OPERATOR)
    fireEvent.click(nav.getByRole('button', { name: 'Đội bot' }))
    const rows = screen.getAllByTestId('bot-row')
    expect(rows[0]).toHaveTextContent('Cần xem')
    expect(rows.at(-1)).toHaveTextContent('Ổn định')
  })

  it('a live incident shows on the home page and its commander gets the next step', async () => {
    render(<App />)
    await signInAs(OPERATOR)
    expect(screen.getByText('Cổng hóa đơn điện tử chậm, bot Thuế quá thời gian')).toBeInTheDocument()
    expect(screen.getByText('Tiếp: ngắt tool liên quan')).toBeInTheDocument()
  })
})
