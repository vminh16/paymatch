// Xem bộ lọc chữ trên web đổi gì. Chạy từ apps/web: node ../../docs/handoff/tools/display_text_probe.mjs
// Dữ liệu nghiệp vụ và chữ người dùng gõ phải giữ nguyên từng ký tự.
import { resolve } from 'node:path'
import { pathToFileURL } from 'node:url'

const root = process.cwd()
const { createServer } = await import(pathToFileURL(resolve(root, 'node_modules/vite/dist/node/index.js')))
const server = await createServer({ root, server: { middlewareMode: true, ws: false }, appType: 'custom', logLevel: 'silent' })
const { displayText } = await server.ssrLoadModule('/src/lib/display-text.ts')
for (const t of ["Công ty Gate software new goods","Quán Open Kitchen, bia Held OK","Số lượng <10 hộp, tổng >5.000.000đ","Gửi qua e-mail: ke_toan@cong_ty.vn","Tệp hoa_don_11.pdf","Mã CUP-PET-500, hóa đơn 1C26TCN·00004821","Sữa new zealand, bulk goods, single origin","Cô Ba mở quán active","Lý do: PRICE_ABOVE_CONTRACT, blocked, red"]) console.log(JSON.stringify(t), '->', JSON.stringify(displayText(t)))
await server.close()
