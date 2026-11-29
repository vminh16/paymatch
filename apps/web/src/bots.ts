import type { BotId } from './api/types'

// `color` is the avatar's head, `accent` a light tint of the same hue (antenna tip, ears, signal).
// All heads share one lightness and saturation so the team reads as one set.
export type BotMeta = { name: string; role: string; color: string; accent: string }

// Display metadata only; the roster itself comes from bot manifests (docs/03-agents/agent-roster.md).
export const BOTS: Record<BotId, BotMeta> = {
  'chief-accountant': {
    name: 'Kế toán trưởng',
    role: 'Điều phối cả đội, viết tờ trình',
    color: '#5f6ee0',
    accent: '#c5cbf7',
  },
  procurement: {
    name: 'Thu mua',
    role: 'Đơn giá, quy cách theo hợp đồng',
    color: '#e0795c',
    accent: '#f8d1c4',
  },
  'accounts-payable': {
    name: 'Công nợ phải trả',
    role: 'Đối chiếu PO, phiếu nhập, hóa đơn',
    color: '#3d93d1',
    accent: '#bfdcf2',
  },
  'fraud-control': {
    name: 'Chống gian lận',
    role: 'Tài khoản nhận, đổi TK, cảnh báo chéo',
    color: '#d4648c',
    accent: '#f4c6d6',
  },
  tax: {
    name: 'Thuế',
    role: 'HĐĐT, mã số thuế, khấu trừ VAT',
    color: '#946ad8',
    accent: '#dccdf4',
  },
  'branch-operations': {
    name: 'Vận hành chi nhánh',
    role: 'Điện nước so với doanh thu quán',
    color: '#2ea295',
    accent: '#b8e6df',
  },
  treasury: {
    name: 'Thủ quỹ',
    role: 'Số dư, hạn trả, kênh trả',
    color: '#d0922f',
    accent: '#f3dcae',
  },
}

export const BOT_IDS = Object.keys(BOTS) as BotId[]
