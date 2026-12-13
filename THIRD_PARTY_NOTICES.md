# 第三方组件

- public/vendor/jsQR.js：jsQR，许可证public/vendor/jsQR-LICENSE.txt。
- public/fonts/fusion-pixel.woff2：Fusion Pixel字体，许可证见同目录。
- public/fonts/noto-sans-sc-ui.woff：Noto Sans SC 的顾客端字符子集，采用 SIL OFL 1.1。许可证见 [OFL-NotoSansSC.txt](public/fonts/licenses/OFL-NotoSansSC.txt)，上游见 [Google Fonts](https://github.com/google/fonts/tree/main/ofl/notosanssc)。
- public/fonts/shiji-street-ink.woff、public/fonts/shiji-glitch-drive.woff、public/fonts/shiji-street-text.woff、public/fonts/shiji-ticket-price.woff 由 Noto Sans SC 派生，采用 SIL OFL 1.1。字体生成脚本接收上游可变 TTF 文件，运行需要 fontTools 和 skia-pathops。[生成脚本](tools/build_customer_fonts.py) · [字体许可证](public/fonts/licenses/OFL-NotoSansSC.txt)
- requirements.txt：qrcode与pypng，安装时遵循上游发布包许可证；.vendor不提交。
- Windows私有Go工具链与编译产物：Go BSD许可证，见tools/edge-proxy/Go-LICENSE.txt；SDK与可执行文件不提交。
- 可选Caddy历史对照组件：Apache 2.0许可证，见tools/caddy/LICENSE；二进制不提交。

Python、Node.js、Nginx以及操作系统运行时由部署者自行安装。第三方许可证与本项目自有代码的权利归属分开处理。
