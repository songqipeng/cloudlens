# CloudLens 文档中心

欢迎来到 CloudLens 文档中心！这里提供完整的产品、开发和使用文档。

---

## 当前产品资料

- [客户版产品手册](PRODUCT_MANUAL.md) 以示例账号演示成本归因、降本核验、合同复核、资金计划与月结，含桌面操作截图。
- [2026 年 12 月回归走查](REGRESSION_2026-12-21.md) 记录复测方法、范围和发现。
- [产品方向](PRODUCT_DIRECTION.md) 说明取舍，任务接续以[执行计划](DEVELOPMENT_PLAN.md)为准。

### 生成客户版手册

在项目根目录运行以下命令。第一步需要 markdown-it-py，生成包含图片的独立 HTML。第二步使用前端项目的 Playwright 和本机 Chrome，检查目录、搜索、配图和分页后输出 PDF。最后一步用 pypdf 校正中文检索文本并核对页码与内部链接。

```sh
.venv/bin/python scripts/build_customer_manual.py
node scripts/print_customer_manual.cjs
.venv/bin/python scripts/check_manual_pdf.py
```

交付文件为 `output/pdf/CloudLens-Product-Manual.html` 和 `output/pdf/CloudLens-Product-Manual.pdf`。正文见 `PRODUCT_MANUAL.md`，配图和版式见 `manual/`。更新截图时使用隔离的示例数据，复核橙色标注的位置。

### 生成内部资料合集

运行 `python3 scripts/build_product_guide.py` 生成 `docs/CloudLens.html`。该合集同时包含内部回归记录和规划，涉及本地费用案例，仅供内部复核。生成件沿用仓库忽略规则。

## 📖 快速导航

### 🚀 快速开始

| 文档 | 说明 |
|------|------|
| [快速开始 (QUICKSTART.md)](./QUICKSTART.md) | CLI 命令行工具快速开始指南 |
| [Web 快速开始 (WEB_QUICKSTART.md)](./WEB_QUICKSTART.md) | Web 界面快速开始指南 |
| [快速参考 (QUICK_REFERENCE.md)](./QUICK_REFERENCE.md) | 常用命令和 API 快速参考 |
| [Shell 补全 (shell_completion.md)](./shell_completion.md) | Bash/Zsh Shell 补全配置 |

### 📹 视频教程

| 文档 | 说明 |
|------|------|
| [视频使用指南 (VIDEO_GUIDE.md)](./VIDEO_GUIDE.md) | **NEW!** Web 界面 3分59秒视频教程 |
| [视频技术报告 (WEB_GUIDE_5MIN_REPORT.md)](./WEB_GUIDE_5MIN_REPORT.md) | 视频制作技术细节和质量报告 |

### 📘 产品文档

| 文档 | 说明 |
|------|------|
| [产品介绍 (PRODUCT_INTRODUCTION.md)](./PRODUCT_INTRODUCTION.md) | CloudLens 产品定位、核心价值和应用场景 |
| [产品能力 (PRODUCT_CAPABILITIES.md)](./PRODUCT_CAPABILITIES.md) | 详细的功能特性和技术能力介绍 |
| [用户手册 (USER_GUIDE.md)](./USER_GUIDE.md) | 完整的使用手册，包含所有功能说明 |

### 🔧 使用指南

| 文档 | 说明 |
|------|------|
| [账单自动获取 (BILL_AUTO_FETCH_GUIDE.md)](./BILL_AUTO_FETCH_GUIDE.md) | 配置账单自动获取和分析 |
| [折扣分析指南 (DISCOUNT_ANALYSIS_GUIDE.md)](./DISCOUNT_ANALYSIS_GUIDE.md) | 折扣趋势分析功能使用说明 |

### 🏗️ 开发文档

| 文档 | 说明 |
|------|------|
| [开发指南 (DEVELOPMENT_GUIDE.md)](./DEVELOPMENT_GUIDE.md) | 环境配置、开发流程和最佳实践 |
| [贡献指南 (CONTRIBUTING.md)](./CONTRIBUTING.md) | 如何参与项目贡献 |
| [插件开发 (PLUGIN_DEVELOPMENT.md)](./PLUGIN_DEVELOPMENT.md) | 开发自定义插件和扩展 |
| [测试指南 (TESTING_GUIDE.md)](./TESTING_GUIDE.md) | 单元测试、集成测试和 E2E 测试 |

### 🏛️ 架构文档

| 文档 | 说明 |
|------|------|
| [技术架构 (TECHNICAL_ARCHITECTURE.md)](./TECHNICAL_ARCHITECTURE.md) | 系统架构、技术栈和设计决策 |
| [项目结构 (PROJECT_STRUCTURE.md)](./PROJECT_STRUCTURE.md) | 目录结构和代码组织说明 |
| [API 参考 (API_REFERENCE.md)](./API_REFERENCE.md) | 后端 API 接口文档 |

### 🗺️ 规划文档

| 文档 | 说明 |
|------|------|
| [2026 综合路线图 (COMPREHENSIVE_ROADMAP_2026.md)](./COMPREHENSIVE_ROADMAP_2026.md) | 2026年产品战略和技术规划 |
| [2026 开发计划 (DEVELOPMENT_PLAN_2026.md)](./DEVELOPMENT_PLAN_2026.md) | 详细的季度开发计划和里程碑 |
| [更新日志 (CHANGELOG.md)](./CHANGELOG.md) | 版本发布记录和功能更新 |

### 📄 其他文档

| 文档 | 说明 |
|------|------|
| [凭证配置示例 (credentials.sample)](./credentials.sample) | 云平台凭证配置示例文件 |

---

## 🎯 按角色推荐阅读

### 👨‍💼 产品经理 / 决策者
1. [产品介绍](./PRODUCT_INTRODUCTION.md) - 了解产品定位和价值
2. [产品能力](./PRODUCT_CAPABILITIES.md) - 了解功能特性
3. [视频使用指南](./VIDEO_GUIDE.md) - 3分59秒快速了解产品
4. [2026 综合路线图](./COMPREHENSIVE_ROADMAP_2026.md) - 了解产品规划

### 👨‍💻 开发者
1. [快速开始](./QUICKSTART.md) - 快速上手
2. [开发指南](./DEVELOPMENT_GUIDE.md) - 环境配置和开发流程
3. [技术架构](./TECHNICAL_ARCHITECTURE.md) - 了解系统设计
4. [API 参考](./API_REFERENCE.md) - API 接口文档
5. [贡献指南](./CONTRIBUTING.md) - 参与项目贡献

### 👥 最终用户
1. [快速开始](./QUICKSTART.md) 或 [Web 快速开始](./WEB_QUICKSTART.md)
2. [视频使用指南](./VIDEO_GUIDE.md) - 观看视频教程
3. [用户手册](./USER_GUIDE.md) - 详细功能说明
4. [快速参考](./QUICK_REFERENCE.md) - 常用命令速查

### 🧪 QA / 测试
1. [测试指南](./TESTING_GUIDE.md) - 测试策略和方法
2. [开发指南](./DEVELOPMENT_GUIDE.md) - 了解开发规范
3. [用户手册](./USER_GUIDE.md) - 功能验收标准

---

## 📚 文档更新说明

### 最新更新 (2026-01-13)
- ✨ **NEW** 添加 [视频使用指南](./VIDEO_GUIDE.md) - Web 界面 3分59秒完整教程
- 📝 更新 [2026 开发计划](./DEVELOPMENT_PLAN_2026.md) - Week 1-5 已完成
- 🗑️ 清理过时的临时文档和进度报告

### 文档维护原则
1. **及时更新** - 功能变更后及时更新文档
2. **删除过时** - 定期清理临时文档和进度报告
3. **用户优先** - 优先维护面向用户的文档
4. **版本标注** - 重要文档标注适用版本

---

## 🔗 外部资源

- **GitHub 仓库**: https://github.com/songqipeng/cloudlens
- **问题反馈**: https://github.com/songqipeng/cloudlens/issues
- **讨论区**: https://github.com/songqipeng/cloudlens/discussions

---

## 📧 联系我们

如果您有任何问题、建议或反馈，欢迎通过以下方式联系我们：

- 提交 Issue: https://github.com/songqipeng/cloudlens/issues
- 发起讨论: https://github.com/songqipeng/cloudlens/discussions

---

**文档版本**: v2.1.0  
**最后更新**: 2026-01-13  
**维护团队**: CloudLens Development Team
