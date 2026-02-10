# Paper Analyzer - 论文分析工具

基于 Claude Agent SDK 的论文自动分析工具，支持批量搜索、分析和总结学术论文。

## 功能特点

- **自动论文分析**: 自动搜索 arXiv/会议论文，按照 6 部分模板生成结构化分析报告
- **批量处理**: 支持从列表文件批量分析多篇论文
- **智能缓存**: 支持断点续传，避免重复分析
- **并发处理**: 可配置并发数，提高处理效率
- **汇总报告**: 生成论文汇总报告，包含链接和通俗语言总结
- **Markdown 输出**: 生成格式良好的 Markdown 分析文件

## 项目结构

```
Paper-Analyzer/
├── src/                    # 源代码
│   ├── run_analyzer.py    # 论文分析主程序
│   └── generate_summary.py # 汇总报告生成器
├── templates/              # 模板文件
│   └── template.txt        # 分析模板
├── analysis/               # 输出目录
│   ├── C1_Attacks/         # 攻击类论文分析
│   ├── C2_Defenses/        # 防御类论文分析
│   ├── C3_Target_Architectures/  # 目标架构类论文分析
│   └── C4_Surveys_and_Studies/  # 综述类论文分析
├── downloads/              # PDF 下载目录
├── list.txt               # 论文列表
├── config.json            # 配置文件
├── requirements.txt       # Python 依赖
└── README.md             # 项目说明
```

## 安装

### 环境要求

- Python 3.10+
- Claude API 访问权限（需要配置 API Key）

### 安装步骤

1. 克隆项目到本地
```bash
git clone <repository-url>
cd Paper-Analyzer
```

2. 安装依赖
```bash
pip install -r requirements.txt
```

3. 配置 API

创建 `~/.claude/settings.json`:
```json
{
  "env": {
    "ANTHROPIC_BASE_URL": "https://api.anthropic.com",
    "ANTHROPIC_AUTH_TOKEN": "your-api-key-here"
  }
}
```

或使用 ccswitch 配置代理。

## 使用方法

### 1. 论文分析

```bash
# 分析所有论文
python src/run_analyzer.py

# 分析指定论文
python src/run_analyzer.py --paper InjecMEM

# 分析指定分类
python src/run_analyzer.py --category C1

# 串行执行
python src/run_analyzer.py --serial

# 强制重新执行
python src/run_analyzer.py --force
```

### 2. 生成汇总报告

```bash
# 生成汇总报告（使用缓存）
python src/generate_summary.py

# 不使用缓存
python src/generate_summary.py --no-cache

# 清空缓存
python src/generate_summary.py --clear-cache

# 设置并发数
python src/generate_summary.py --workers 5
```

## 论文列表格式

编辑 `list.txt`:

```
Attacks
1. Paper Title 1
2. Paper Title 2

Defenses
1. Paper Title 3
2. Paper Title 4
```

## 分析模板

分析报告包含 6 个部分：

1. **已有方法的不足/目前场景缺陷（Prior Limitation）**
2. **研究动机（Motivation）**
3. **场景与威胁假设（Assumption / Threat Model）**
4. **论文解决的具体任务**
5. **核心机制**
6. **实验环境**

## 配置说明

`config.json`:

```json
{
  "model": "claude-opus-4-5",
  "max_workers": 3,
  "retry_count": 2,
  "continue_on_error": false
}
```

## 输出格式

每篇论文生成独立的 Markdown 文件：

```markdown
# Paper Title

**会议**: [会议名称] [年份]

**类别**: C1 - Attacks

---

### 1. 已有方法的不足/目前场景缺陷（Prior Limitation）

...

### 2. 研究动机（Motivation）

...

... (共 6 个部分)
```

## 常见问题

### Q: 如何添加新的论文分类？

A: 编辑 `list.txt`，在文件顶部添加分类名称即可。

### Q: 分析中断后如何继续？

A: 默认会自动跳过已完成的论文。使用 `--force` 可强制重新执行。

### Q: 如何修改使用的模型？

A: 编辑 `config.json` 中的 `model` 字段。

## 许可证

MIT License

## 贡献

欢迎提交 Issue 和 Pull Request。
