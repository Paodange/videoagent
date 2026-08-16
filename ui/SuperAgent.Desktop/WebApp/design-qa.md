# Design QA

- reference: `exec-50f80582-566d-413a-9e6b-d688d39c1ea1.png`（用户选择的方案 3）
- viewport: 1487 × 1058（应用内浏览器；实际页面截图宽 1472，差值来自浏览器滚动条）
- comparison: `qa/comparison.png`
- functional checks: 自然语言输入、时长切换、扫描/分析/AI建议/叙事生成独立状态、智能优化前置校验、选段依据弹窗、视频播放、确认方案和导入剪映状态均通过
- runtime checks: 浏览器控制台无警告或错误；WPF + WebView2 进程成功初始化并保持响应
- visual checks: 导航层级、主提示框、标签组、素材卡片、三项保障、五步进度、独立滚动的素材分析明细、分析摘要、视频预览、创作概览和固定主按钮均延续参考稿；1365×768 与 1024×700 无裁切、溢出或异常空白
- accepted differences: 参考稿包含 Windows 标题栏，浏览器实现不包含；实现保留更清晰的中文字号与真实生成素材图，未影响布局结构和视觉方向
- final result: passed
