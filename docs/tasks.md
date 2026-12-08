# 四人当前任务与企业需求对应

更新于 2026-12-08。上期安排见[11月9日至15日计划](weekly-2026-11-09.md)，需求原编号见[企业需求对应表](requirements-traceability.md)。

## 穿搭推荐（2026-12-08）

FR-VTO-08 首版基于 `61223f1`。连接衣柜后，在试衣页的「当前搭配」下点「穿搭推荐」。选中上衣或下装后可为该件找互补单品，也可直接选择通勤、日常休闲或轻运动。点「试穿」更新当前搭配。已有帽子和配饰保留。

排序使用当前游客衣柜的品类、名称、颜色和现有 `tags`。明确的场景标签可使用「通勤」「日常休闲」「轻运动」。推荐无须拍摄或调用推理，试穿建议沿用现有实时预览和手动拍照生成入口。

| 成员 | 下一项交付 | GitHub Issue |
| --- | --- | --- |
| Miqi9880 | 校园服务版本核对、镜子端验收与发布审查 | [#100](https://github.com/Miqi9880/smart-fitting-mirror/issues/100) |
| haiyangniu191-design | 核验服装元数据、现有接口和旧目录兼容 | [#101](https://github.com/Miqi9880/smart-fitting-mirror/issues/101) |
| lyf-bee | 用合成输入验证下装与连衣裙替换、帽子保留 | [#102](https://github.com/Miqi9880/smart-fitting-mirror/issues/102) |
| yyyrrrxxx | Android 交互审阅及 TalkBack、键盘和大字号验收 | [#103](https://github.com/Miqi9880/smart-fitting-mirror/issues/103) |

## 11月9日至15日计划

下周总目标是用获准样例把 **单件上衣 FLUX 拍照生成** 接到现有流程（企业 FR-VTO-05／06），同时收敛 **二维实时贴合**（FR-VTO-04）与 **视频大屏交互**（FR-VID-05）各一个可验收增量。现场、真人、相机、镜子触摸和性能统一由 Miqi9880 验证；成员用模拟器、合成输入或获准静态样例。

| 人员／长期 Issue | 下周主要交付 | 提前完成后 |
| --- | --- | --- |
| Miqi9880／[#3](https://github.com/Miqi9880/smart-fitting-mirror/issues/3)、[#26](https://github.com/Miqi9880/smart-fitting-mirror/issues/26) | FLUX 回环服务已部署并通过获准样例联调，接着验 App 生成流程和镜子现场 | 二维贴合复审及素材支持 |
| haiyangniu191-design／[#5](https://github.com/Miqi9880/smart-fitting-mirror/issues/5) | 本地提供方 CLI、生成任务接线、匿名统计分类及 stub 成功／失败／超时／会话清理验证已完成，待审分支见[接入验证报告](reports/local-model-integration-2026-11-06.md) | 实际端到端由负责人用获准样例联测。正式授权视频素材标为待定，等企业确认供片与授权安排 |
| lyf-bee／[#6](https://github.com/Miqi9880/smart-fitting-mirror/issues/6) | #60 由负责人复审；从合成输入确认并改善一款半裙的贴合，或交归因报告 | 按复审结果收尾，明确其他贴合问题所缺输入 |
| yyyrrrxxx／[#7](https://github.com/Miqi9880/smart-fitting-mirror/issues/7) | 视频页读屏、焦点和大字号查漏；模拟器受阻时先交静态修复与待跑清单 | 用现有 MOCK 回归生成等待、失败、结果切换 |

## 基线与边界

- [#55](https://github.com/Miqi9880/smart-fitting-mirror/pull/55) 已合并独立适配器，后端全量 193 通过、1 跳过；默认 MOCK，COS/Aidge 保持暂停。
- FLUX.2 klein 4B 固定权重已在老师服务器用 5 组获准上衣样例做过扩展验证，两轮共出 10 张图。模型已加载后的推理约 3.1–3.8 秒，尚待测 App 端到端；纽扣、细字和手部接触仍会有偏差。
- [FLUX 部署](reports/flux-worker-2026-11-06.md)已验证真实 PNG、忙碌、超时、断开恢复及停服显存释放。已完成获准 CG 的后端会话闭环，公共 CLI 和 App 现场复测继续。
- 老师认为 3D 样件实机效果未达预期，负责人暂停该路线。实时侧继续改进二维贴合。
- 原图／生成结果切换、贴合目标选择、视频接口和播放器均已有实现。只补尚缺的验证和已复现问题。

每人一个主要任务。周一 11/9 确认输入和分工，周三 11/11 回填首个结果或阻塞，周五 11/13 争取可审阅 PR／报告。周末视条件联调，提前完成可立即接下一项。日期是进度检查点，按企业滚动交付。

先保存个人改动，从最新 `main` 开分支。PR 关联原 Issue，写明基线提交、复现输入、验证命令和实际结果、未验项；由负责人审查合并。公共合同或跨模块改动先在 Issue 协调。凭证、原始人像、权重与生成图片只留在授权位置。

[上一期计划](weekly-2026-11-02.md)保留历史分工及验证记录。
