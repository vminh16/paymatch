import type { BotId } from './api/types'

// `color` is the avatar's head, `accent` a light tint of the same hue (antenna tip, ears, signal).
// All heads share one lightness and saturation so the team reads as one set.
export type BotMeta = { name: string; role: string; color: string; accent: string; suggestions: string[] }

// Display metadata only; the roster itself comes from bot manifests (docs/03-agents/agent-roster.md).
export const BOTS: Record<BotId, BotMeta> = {
  'chief-accountant': {
    name: 'Kế toán trưởng',
    role: 'Điều phối cả đội, viết tờ trình',
    color: '#5f6ee0',
    accent: '#c5cbf7',
    suggestions: ['Hôm nay có hóa đơn nào cần tôi xem?', 'Tổng chi cho NCC sữa tháng 11 là bao nhiêu?', 'NCC nào tăng giá so với hợp đồng tháng này?', 'Tóm tắt hàng chờ duyệt'],
  },
  procurement: {
    name: 'Thu mua',
    role: 'Đơn giá, quy cách theo hợp đồng',
    color: '#e0795c',
    accent: '#f8d1c4',
    suggestions: ['NCC nào đổi quy cách đóng gói gần đây?', 'Giá cà phê hạt 3 tháng qua thế nào?'],
  },
  'accounts-payable': {
    name: 'Công nợ phải trả',
    role: 'Đối chiếu PO, phiếu nhập, hóa đơn',
    color: '#3d93d1',
    accent: '#bfdcf2',
    suggestions: ['Hóa đơn nào chưa có phiếu nhập?', 'Công nợ còn lại với Sữa Đồng Xanh?'],
  },
  'fraud-control': {
    name: 'Chống gian lận',
    role: 'Tài khoản nhận, đổi TK, cảnh báo chéo',
    color: '#d4648c',
    accent: '#f4c6d6',
    suggestions: ['Có yêu cầu đổi tài khoản nào đang chờ?', 'NCC nào đang có cảnh báo chéo?'],
  },
  tax: {
    name: 'Thuế',
    role: 'HĐĐT, mã số thuế, khấu trừ VAT',
    color: '#946ad8',
    accent: '#dccdf4',
    suggestions: ['Hóa đơn nào có rủi ro mất khấu trừ VAT?', 'MST của NCC si-rô còn hoạt động không?'],
  },
  'branch-operations': {
    name: 'Vận hành chi nhánh',
    role: 'Điện nước so với doanh thu quán',
    color: '#2ea295',
    accent: '#b8e6df',
    suggestions: ['Quán nào điện nước bất thường tháng này?', 'So tiền nước quán 3 với doanh thu'],
  },
  treasury: {
    name: 'Thủ quỹ',
    role: 'Số dư, hạn trả, kênh trả',
    color: '#d0922f',
    accent: '#f3dcae',
    suggestions: ['Số dư có đủ trả các hóa đơn đến hạn tuần này?', 'Hôm nay còn bao nhiêu hạn mức tự chi?'],
  },
}

export const BOT_IDS = Object.keys(BOTS) as BotId[]
