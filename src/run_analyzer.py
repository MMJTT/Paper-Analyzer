#!/usr/bin/env python3
"""
论文分析器启动脚本
使用 Claude Agent SDK 启动 subagent 分析论文
"""

import re
import os
import sys
import json
import asyncio
import argparse
import time
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional
from datetime import datetime


def setup_ccswitch_env():
    """从 ccswitch 配置加载环境变量"""
    settings_path = Path.home() / ".claude" / "settings.json"
    if settings_path.exists():
        try:
            with open(settings_path, "r", encoding="utf-8") as f:
                settings = json.load(f)
            env = settings.get("env", {})
            for key, value in env.items():
                if key not in os.environ:  # 不覆盖已有环境变量
                    os.environ[key] = value
            return env
        except Exception as e:
            print(f"[警告] 无法读取 ccswitch 配置: {e}")
    return {}


# 加载 ccswitch 配置
ccswitch_env = setup_ccswitch_env()

# Claude Agent SDK
from claude_agent_sdk import query, ClaudeAgentOptions, AgentDefinition
from claude_agent_sdk import (
    AssistantMessage,
    SystemMessage,
    ResultMessage,
    UserMessage,
    TextBlock,
    ThinkingBlock,
    ToolUseBlock,
    ToolResultBlock,
)

# 工作目录
WORK_DIR = Path(__file__).parent
LIST_FILE = WORK_DIR / "list.txt"
TEMPLATE_FILE = WORK_DIR / "template.txt"
ANALYSIS_DIR = WORK_DIR / "analysis"
DOWNLOADS_DIR = WORK_DIR / "downloads"
DEFAULT_STATE_FILE = ANALYSIS_DIR / "run_state.json"
DEFAULT_CONFIG_FILE = WORK_DIR / "config.json"


def load_config(config_file: Path) -> dict:
    """加载配置文件"""
    default_config = {
        "model": "claude-opus-4-5",
        "max_workers": 3,
        "retry_count": 2,
        "continue_on_error": False,
    }
    if config_file.exists():
        try:
            with open(config_file, "r", encoding="utf-8") as f:
                user_config = json.load(f)
                default_config.update(user_config)
        except Exception as e:
            print(f"[警告] 无法读取配置文件: {e}")
    return default_config


def load_state(state_file: Path) -> dict:
    """加载状态记录"""
    if state_file.exists():
        try:
            with open(state_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def save_state(state_file: Path, state: dict):
    """保存状态记录（原子操作）"""
    state_file.parent.mkdir(parents=True, exist_ok=True)
    # 先写入临时文件，再重命名，确保原子性
    temp_file = state_file.with_suffix(".tmp")
    with open(temp_file, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    temp_file.replace(state_file)


def get_output_paths(paper: "Paper") -> Path:
    """获取论文的输出文件路径"""
    short_name = get_paper_short_name(paper.title)
    category_dir = f"{paper.category}_{paper.category_name}"
    output_dir = ANALYSIS_DIR / category_dir
    report_file = output_dir / f"{short_name}.md"
    return report_file


def is_paper_completed(paper: "Paper", state: dict) -> bool:
    """检查论文是否已完成分析"""
    short_name = get_paper_short_name(paper.title)
    report_file = get_output_paths(paper)

    # 检查状态记录
    record = state.get(short_name)
    if isinstance(record, dict) and record.get("status") in {"success", "skipped"}:
        return report_file.exists()

    # 如果没有状态记录，检查文件是否存在
    return report_file.exists()


@dataclass
class Paper:
    """论文信息"""
    title: str
    venue: str  # 会议/期刊
    year: str
    category: str  # T1、T2、T3 等
    category_name: str  # 感知工具、动作执行工具、Agent数据层等
    description: str = ""  # 核心内容描述


@dataclass
class AnalysisResult:
    """分析结果"""
    paper: str  # 论文简称
    status: str  # success, error, skipped, timeout
    error: Optional[str] = None  # 错误信息
    duration_ms: Optional[float] = None  # 耗时（毫秒）
    cost_usd: Optional[float] = None  # 费用（美元）
    num_turns: Optional[int] = None  # 对话轮次
    retry_count: int = 0  # 重试次数


def parse_paper_list(file_path: Path) -> list[Paper]:
    """解析论文列表文件（支持新格式：纯文本分类 + 编号论文）"""
    papers = []
    current_category = ""
    current_category_name = ""
    seen_titles = set()  # 用于去重

    # 已知分类映射
    category_map = {
        "Attacks": ("C1", "Attacks"),
        "Defenses": ("C2", "Defenses"),
        "Target Architectures": ("C3", "Target_Architectures"),
        "Surveys and Studies": ("C4", "Surveys_and_Studies"),
    }

    with open(file_path, "r", encoding="utf-8") as f:
        content = f.read()

    lines = content.split("\n")

    for line_num, line in enumerate(lines, 1):
        # 去掉行号前缀（如果有）
        line = re.sub(r'^\s*\d+[→:]\s*', '', line)
        line = line.strip()

        if not line:
            continue

        # 检测分类标题（新格式：纯文本分类名）
        if line in category_map:
            current_category, category_display = category_map[line]
            current_category_name = category_display
            continue

        # 检测旧格式 emoji 分类标题
        emoji_category_match = re.match(r'^([⚔️🛡️🏗️📚])\s*(.+)', line)
        if emoji_category_match:
            emoji = emoji_category_match.group(1)
            category_text = emoji_category_match.group(2).strip()

            # 映射 emoji 到简短的 category_id 和无 emoji 的名称
            emoji_map = {
                "⚔️": ("C1", "Attacks"),
                "🛡️": ("C2", "Defenses"),
                "🏗️": ("C3", "Target_Architectures"),
                "📚": ("C4", "Surveys_and_Studies"),
            }
            current_category, category_name = emoji_map.get(emoji, ("CX", category_text))
            current_category_name = category_name
            continue

        # 检测旧格式 T1/T2/T3 分类
        category_match = re.match(r'^([Tt]\d+)[：:]\s*(.+)', line)
        if category_match:
            current_category = category_match.group(1).upper()
            current_category_name = category_match.group(2).strip()
            continue

        # 匹配论文条目（新格式：数字编号 + 标题）
        # 去掉数字编号前缀（如 "1. ", "2. ", "10. "）
        numbered_match = re.match(r'^(\d+)[.\s]\s*(.+)', line)
        if numbered_match:
            title = numbered_match.group(2).strip()

            # 检查是否包含年份信息 (如 "(2021–2025)")
            year_match = re.search(r'\((\d{4})[–-](\d{4}|Present|\.\.|....)\)', title)
            venue = "Unknown"
            year = "Unknown"
            if year_match:
                year = f"{year_match.group(1)}-{year_match.group(2)}"

            # 去重检测
            if title in seen_titles:
                print(f"[警告] 第 {line_num} 行发现重复论文: {title}，已跳过")
                continue
            seen_titles.add(title)

            if not current_category:
                print(f"[警告] 第 {line_num} 行论文 '{title[:30]}...' 没有分类，已跳过")
                continue

            papers.append(Paper(
                title=title,
                venue=venue,
                year=year,
                category=current_category,
                category_name=current_category_name,
                description=""
            ))
            continue

        # 旧格式：匹配论文条目（以 • 开头，带会议年份）
        paper_match = re.match(r'^[•·]\s*(.+?)\s*\((\w+)\s+(\d{4})\)', line)
        if paper_match:
            title = paper_match.group(1).strip()
            venue = paper_match.group(2).strip()
            year = paper_match.group(3).strip()

            # 去重检测
            if title in seen_titles:
                print(f"[警告] 第 {line_num} 行发现重复论文: {title}，已跳过")
                continue
            seen_titles.add(title)

            if not current_category:
                print(f"[警告] 第 {line_num} 行论文 '{title}' 没有分类，已跳过")
                continue

            papers.append(Paper(
                title=title,
                venue=venue,
                year=year,
                category=current_category,
                category_name=current_category_name,
                description=""
            ))

    return papers


def get_paper_short_name(title: str) -> str:
    """从论文标题提取简短名称（优化版）"""
    # 扩展的名称映射表（包含常见的论文项目名称）
    # 按长度降序排列，优先匹配更具体的关键词
    name_map = [
        # 长且具体的名称优先
        ("RAG-Thief", "RAG-Thief"),
        ("TrojanRAG", "TrojanRAG"),
        ("RAG-leaks", "RAG-leaks"),
        ("PoisonedRAG", "PoisonedRAG"),
        ("CorruptRAG", "CorruptRAG"),
        ("Virtual Prompt Injection", "VirtualPromptInjection"),
        ("Multi-step Jailbreaking", "Multi-step_Jailbreaking"),
        ("Backdooring Instruction-Tuned", "Backdooring_Instruction-Tuned"),
        ("Generating Is Believing", "Generating_Is_Believing"),
        ("Extracting Training Data", "Extracting_Training_Data"),
        ("Targeting the Core", "Targeting_the_Core"),
        ("Abusing Images and Sounds", "Abusing_Images_and_Sounds"),
        # 现有项目
        ("OSWorld", "OSWorld"),
        ("OmniACT", "OmniACT"),
        ("ViperGPT", "ViperGPT"),
        ("WebShop", "WebShop"),
        ("SeeAct", "SeeAct"),
        ("UI-TARS", "UI-TARS"),
        ("Ferret", "Ferret"),
        ("CogAgent", "CogAgent"),
        ("CATP-LLM", "CATP-LLM"),
        ("Gorilla", "Gorilla"),
        ("ToolLLM", "ToolLLM"),
        ("Toolformer", "Toolformer"),
        ("CodeAct", "CodeAct"),
        ("RestGPT", "RestGPT"),
        ("API-Bank", "API-Bank"),
        ("ToolQA", "ToolQA"),
        ("ET-Agent", "ET-Agent"),
        ("ToolOrchestra", "ToolOrchestra"),
        ("ToolRM", "ToolRM"),
        ("RITE", "RITE"),
        ("TaskWeaver", "TaskWeaver"),
        ("LiveMCPBench", "LiveMCPBench"),
        ("MCP-Universe", "MCP-Universe"),
    ]

    # 首先尝试完整匹配（按长度降序）
    for item in name_map:
        if isinstance(item, tuple):
            key, value = item
        else:
            key, value = item, item

        if key.lower() in title.lower():
            return value

    # 提取主要方法名称（通常是第一个或最短的专有名词）
    # 匹配大写单词或带连字符的词
    words = title.split()

    # 寻找最可能的专有名词（大写开头或包含连字符）
    candidates = []
    for word in words:
        # 跳过常见介词和连词
        if word.lower() in {"from", "with", "for", "and", "the", "in", "of", "on", "against", "via"}:
            continue
        # 保留大写开头的词、带连字符的词、全大写的缩写
        if word and (word[0].isupper() or "-" in word or word.isupper()):
            candidates.append(word)

    # 如果找到候选词，取前两个
    if candidates:
        result = "_".join(candidates[:2])
        # 清理特殊字符
        result = result.replace(":", "").replace(",", "").replace("(", "").replace(")", "")
        # 限制长度
        if len(result) <= 50:
            return result

    # 兜底：取前3个词
    words = title.split()[:3]
    return "_".join(words).replace(":", "").replace(",", "")


def build_agent_prompt(paper: Paper, template_content: str) -> str:
    """构建 subagent 的任务 prompt"""
    short_name = get_paper_short_name(paper.title)
    category_dir = f"{paper.category}_{paper.category_name}"
    output_dir = ANALYSIS_DIR / category_dir
    report_file = output_dir / f"{short_name}.md"

    prompt = f"""你是一个专业的论文分析助手。请完成以下任务：

## 论文信息
- 标题: {paper.title}
- 会议: {paper.venue}
- 年份: {paper.year}
- 类别: {paper.category} - {paper.category_name}

## 任务 1: 搜索并获取论文

1. 使用 WebSearch 搜索: "{paper.title} arxiv pdf"
2. 从搜索结果中找到 arxiv 或其他学术网站的论文页面
3. 使用 WebFetch 获取论文内容（摘要、方法、实验等关键信息）
4. 如果无法直接获取 PDF，尝试搜索论文的 HTML 版本或摘要页面

## 任务 2: 分析论文

按以下模板格式分析论文：

### 分析模板（6 个部分）

{template_content}

## 任务 3: 多轮审阅（至少 3 轮）

完成初稿后，进行至少 3 轮自我审阅：

### 审阅标准
- Prior Limitation 是否准确引用原文，没有自行发挥？
- Motivation 是否与作者原意一致？
- 场景假设是否完整？
- 核心机制描述是否清晰准确？
- 实验环境信息是否完整？

### 每轮审阅流程
1. 以 reviewer 角色审阅当前分析
2. 列出具体问题和修改建议
3. 执行修改

## 输出要求

**重要：最终输出的 markdown 文件只包含 6 个核心部分，不要包含审阅记录**

1. 将最终分析报告写入: {report_file}
   格式：
   ```markdown
   # {paper.title}

   **会议**: {paper.venue} {paper.year}

   **类别**: {paper.category} - {paper.category_name}

   ---

[只包含 6 个核心部分的分析报告内容]
   ```

2. **不要添加**：
   - 补充信息（作者、机构、来源等）
   - 审阅记录（多轮审阅过程）
   - 分析完成时间、分析者、数据来源等元信息

3. 确保目录存在，如果不存在则创建

开始执行任务。
"""
    return prompt


async def analyze_paper(
    paper: Paper,
    template_content: str,
    model: str,
    retry_count: int = 2,
    state_file: Optional[Path] = None,
    state: Optional[dict] = None,
    state_lock: Optional[asyncio.Lock] = None,
    current_index: int = 0,
    total_count: int = 1,
    start_time: float = 0,
) -> AnalysisResult:
    """使用 Claude Agent SDK 分析单篇论文（带重试和进度跟踪）"""
    short_name = get_paper_short_name(paper.title)
    category_dir = f"{paper.category}_{paper.category_name}"

    # 计算进度
    progress = (current_index / total_count) * 100
    elapsed = time.time() - start_time
    if current_index > 0:
        avg_time_per_paper = elapsed / current_index
        remaining = avg_time_per_paper * (total_count - current_index)
        eta_str = f", 预计剩余: {remaining/60:.1f}分钟"
    else:
        eta_str = ""

    print(f"\n{'='*70}")
    print(f"[{current_index+1}/{total_count}] ({progress:.1f}%{eta_str}) 分析论文: {short_name} ({paper.venue} {paper.year})")
    print(f"{'='*70}")

    prompt = build_agent_prompt(paper, template_content)

    for attempt in range(retry_count + 1):
        try:
            result_text = ""
            duration_ms = 0
            cost_usd = 0
            num_turns = 0

            async for message in query(
                prompt=prompt,
                options=ClaudeAgentOptions(
                    allowed_tools=["Read", "Write", "Edit", "Glob", "Grep", "Bash", "WebSearch", "WebFetch"],
                    permission_mode="bypassPermissions",
                    model=model,
                    cwd=str(WORK_DIR),
                )
            ):
                if isinstance(message, AssistantMessage):
                    for block in message.content:
                        if isinstance(block, TextBlock):
                            print(block.text, end="", flush=True)
                            result_text += block.text
                        elif isinstance(block, ThinkingBlock):
                            thinking_preview = block.thinking[:150].replace("\n", " ")
                            print(f"\n💭 [思考] {thinking_preview}...", flush=True)
                        elif isinstance(block, ToolUseBlock):
                            tool_input_preview = str(block.input)
                            if len(tool_input_preview) > 150:
                                tool_input_preview = tool_input_preview[:150] + "..."
                            print(f"\n🔧 [{block.name}] {tool_input_preview}", flush=True)
                        elif isinstance(block, ToolResultBlock):
                            content_preview = str(block.content) if block.content else ""
                            if len(content_preview) > 200:
                                content_preview = content_preview[:200] + "..."
                            status = "❌" if block.is_error else "✅"
                            print(f"   {status} {content_preview}", flush=True)

                elif isinstance(message, SystemMessage):
                    print(f"\n⚙️  [{message.subtype}]", flush=True)

                elif isinstance(message, ResultMessage):
                    result_text = message.result or result_text
                    cost_usd = message.total_cost_usd
                    duration_ms = message.duration_ms
                    num_turns = message.num_turns

                    cost_str = f"${cost_usd:.4f}" if cost_usd else "N/A"
                    duration_str = f"{duration_ms / 1000:.1f}s" if duration_ms else "N/A"
                    print(f"\n📊 [完成] 耗时: {duration_str} | 费用: {cost_str} | 轮次: {num_turns}", flush=True)

            print(f"\n✅ [{short_name}] 分析完成")

            # 保存状态
            if state_file and state is not None and state_lock:
                async with state_lock:
                    short_name_key = get_paper_short_name(paper.title)
                    state[short_name_key] = {
                        "status": "success",
                        "timestamp": datetime.now().isoformat(),
                        "duration_ms": duration_ms,
                        "cost_usd": cost_usd,
                        "num_turns": num_turns,
                    }
                    save_state(state_file, state)

            return AnalysisResult(
                paper=short_name,
                status="success",
                duration_ms=duration_ms,
                cost_usd=cost_usd,
                num_turns=num_turns,
                retry_count=attempt,
            )

        except Exception as e:
            error_msg = str(e)
            print(f"\n❌ [{short_name}] 第 {attempt + 1} 次尝试失败: {error_msg}")

            if attempt < retry_count:
                wait_time = (attempt + 1) * 2  # 指数退避
                print(f"⏳ {wait_time} 秒后重试...")
                await asyncio.sleep(wait_time)
            else:
                # 所有重试都失败，保存错误状态
                if state_file and state is not None and state_lock:
                    async with state_lock:
                        short_name_key = get_paper_short_name(paper.title)
                        state[short_name_key] = {
                            "status": "error",
                            "error": error_msg,
                            "timestamp": datetime.now().isoformat(),
                        }
                        save_state(state_file, state)

                return AnalysisResult(
                    paper=short_name,
                    status="error",
                    error=error_msg,
                    retry_count=attempt,
                )


async def analyze_papers_parallel(
    papers: list[Paper],
    template_content: str,
    model: str,
    max_workers: int,
    retry_count: int = 2,
    state_file: Optional[Path] = None,
    state: Optional[dict] = None,
    start_time: float = 0,
) -> list[AnalysisResult]:
    """并行分析多篇论文（带进度跟踪）"""
    semaphore = asyncio.Semaphore(max_workers)
    state_lock = asyncio.Lock()
    results: list[AnalysisResult] = []

    async def analyze_with_semaphore(index: int, paper: Paper) -> AnalysisResult:
        async with semaphore:
            return await analyze_paper(
                paper=paper,
                template_content=template_content,
                model=model,
                retry_count=retry_count,
                state_file=state_file,
                state=state,
                state_lock=state_lock,
                current_index=index,
                total_count=len(papers),
                start_time=start_time,
            )

    # 使用 asyncio.TaskGroup 来更好地管理任务（Python 3.11+）
    # 创建所有任务
    tasks = [analyze_with_semaphore(i, paper) for i, paper in enumerate(papers)]

    # 使用 gather 并返回所有结果
    results = await asyncio.gather(*tasks, return_exceptions=True)

    # 处理异常结果
    final_results: list[AnalysisResult] = []
    for i, result in enumerate(results):
        if isinstance(result, Exception):
            # 记录异常
            paper = papers[i]
            short_name = get_paper_short_name(paper.title)
            final_results.append(AnalysisResult(
                paper=short_name,
                status="error",
                error=str(result),
                retry_count=retry_count
            ))
        else:
            final_results.append(result)

    return final_results


def generate_summary(papers: list[Paper], results: list[AnalysisResult]):
    """生成汇总报告（增强版，带统计信息）"""
    summary_path = ANALYSIS_DIR / "summary.md"

    # 按分类组织论文
    categories = {}
    for paper in papers:
        if paper.category not in categories:
            categories[paper.category] = {
                "name": paper.category_name,
                "papers": []
            }
        categories[paper.category]["papers"].append(paper)

    # 统计信息
    success_count = sum(1 for r in results if r.status == "success")
    error_count = sum(1 for r in results if r.status == "error")
    skipped_count = sum(1 for r in results if r.status == "skipped")
    total_duration_ms = sum(r.duration_ms or 0 for r in results)
    total_cost_usd = sum(r.cost_usd or 0 for r in results)

    content = f"""# 论文分析汇总

生成时间: {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}

## 📊 总体统计

- **总论文数**: {len(papers)} 篇
- **成功**: {success_count} 篇 ✅
- **失败**: {error_count} 篇 ❌
- **跳过**: {skipped_count} 篇 ⏭️
- **总耗时**: {total_duration_ms / 1000 / 60:.1f} 分钟
- **总费用**: ${total_cost_usd:.4f}
- **平均每篇**: {total_duration_ms / 1000 / len(results) if results else 0:.1f} 秒, ${total_cost_usd / len(results) if results else 0:.4f}

---

"""

    # 按分类生成表格
    for cat_id in sorted(categories.keys()):
        cat_info = categories[cat_id]
        cat_papers = cat_info["papers"]
        cat_name = cat_info["name"]
        category_dir = f"{cat_id}_{cat_name}"

        content += f"## {cat_id}: {cat_name}\n\n"
        content += "| 论文 | 会议 | 年份 | 状态 | 费用 | 耗时 |\n"
        content += "|------|------|------|------|------|------|\n"

        for paper in cat_papers:
            short_name = get_paper_short_name(paper.title)
            result = next((r for r in results if r.paper == short_name), None)

            if result:
                status = result.status
                cost_str = f"${result.cost_usd:.4f}" if result.cost_usd else "N/A"
                duration_str = f"{result.duration_ms / 1000:.1f}s" if result.duration_ms else "N/A"
            else:
                status = "pending"
                cost_str = "N/A"
                duration_str = "N/A"

            status_emoji = "✅" if status == "success" else "❌" if status == "error" else "⏭️" if status == "skipped" else "⏳"
            content += f"| [{short_name}]({category_dir}/{short_name}.md) | {paper.venue} | {paper.year} | {status_emoji} | {cost_str} | {duration_str} |\n"

        content += "\n"

    with open(summary_path, "w", encoding="utf-8") as f:
        f.write(content)

    print(f"\n📄 汇总报告已生成: {summary_path}")


async def main():
    # 加载配置文件
    config = load_config(DEFAULT_CONFIG_FILE)

    parser = argparse.ArgumentParser(
        description="论文分析器 (Claude Agent SDK)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  %(prog)s                          # 使用默认配置分析所有论文
  %(prog)s --paper OSWorld          # 只分析指定论文
  %(prog)s --category T1            # 只分析 T1 类别
  %(prog)s --dry-run                # 预览将要分析的论文
  %(prog)s --serial --retry 3       # 串行执行，失败重试3次
        """
    )
    parser.add_argument("--paper", type=str, help="只分析指定论文 (使用简称如 OSWorld)")
    parser.add_argument("--category", type=str, help="只分析指定类别 (如 T1, T2, T3)")
    parser.add_argument("--dry-run", action="store_true", help="只显示将要分析的论文，不实际执行")
    parser.add_argument("--model", type=str, default=config["model"], help=f"使用的模型 (默认: {config['model']})")
    parser.add_argument("--max-workers", type=int, default=config["max_workers"], help=f"最大并行数 (默认: {config['max_workers']})")
    parser.add_argument("--serial", action="store_true", help="串行执行（不并行）")
    parser.add_argument("--retry", type=int, default=config["retry_count"], help=f"失败重试次数 (默认: {config['retry_count']})")
    parser.add_argument("--continue-on-error", action="store_true", default=config["continue_on_error"], help="遇到错误继续执行（不中断）")
    parser.add_argument(
        "--state-file",
        type=str,
        default=str(DEFAULT_STATE_FILE),
        help="完成记录 state 文件路径（默认: analysis/run_state.json）",
    )
    parser.add_argument(
        "--config",
        type=str,
        default=str(DEFAULT_CONFIG_FILE),
        help="配置文件路径（默认: config.json）",
    )
    parser.add_argument(
        "--no-resume",
        action="store_true",
        help="不读取/不跳过已完成论文（每次都重新执行）",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="强制重新执行（等价于 --no-resume）",
    )
    parser.add_argument(
        "--reset-state",
        action="store_true",
        help="清空 state 文件（不会删除已生成的分析文件）",
    )
    args = parser.parse_args()

    state_file = Path(args.state_file)
    state_lock = asyncio.Lock()
    if args.reset_state:
        save_state(state_file, {})
        print(f"已清空 state 文件: {state_file}")
    state = load_state(state_file)

    # 显示 API 配置
    base_url = ccswitch_env.get("ANTHROPIC_BASE_URL") or os.environ.get("ANTHROPIC_BASE_URL")
    auth_token = ccswitch_env.get("ANTHROPIC_AUTH_TOKEN") or os.environ.get("ANTHROPIC_AUTH_TOKEN")
    if base_url:
        print(f"🔗 Base URL: {base_url}")
    if auth_token:
        print(f"🔑 Auth: {'PROXY_MANAGED (代理模式)' if auth_token == 'PROXY_MANAGED' else '已配置'}")

    # 确保目录存在
    DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)

    # 解析论文列表
    print("\n📚 解析论文列表...")
    papers = parse_paper_list(LIST_FILE)
    print(f"✅ 共找到 {len(papers)} 篇论文")

    # 读取模板
    with open(TEMPLATE_FILE, "r", encoding="utf-8") as f:
        template_content = f.read()

    # 确保所有分类的目录都存在
    categories = set(p.category for p in papers)
    for cat in categories:
        for p in papers:
            if p.category == cat:
                category_dir = f"{p.category}_{p.category_name}"
                (ANALYSIS_DIR / category_dir).mkdir(parents=True, exist_ok=True)
                break

    # 过滤论文
    if args.paper:
        papers = [p for p in papers if get_paper_short_name(p.title).lower() == args.paper.lower()]
        if not papers:
            print(f"❌ 未找到论文: {args.paper}")
            sys.exit(1)

    if args.category:
        papers = [p for p in papers if p.category.upper() == args.category.upper()]

    # 默认跳过已完成
    resume_enabled = not (args.no_resume or args.force)
    skipped_results: list[AnalysisResult] = []
    papers_to_run: list[Paper] = []
    if resume_enabled:
        for p in papers:
            if is_paper_completed(p, state):
                short_name = get_paper_short_name(p.title)
                skipped_results.append(AnalysisResult(paper=short_name, status="skipped"))
            else:
                papers_to_run.append(p)
    else:
        papers_to_run = papers

    if resume_enabled and skipped_results:
        print(f"\n⏭️ 将跳过已完成论文: {len(skipped_results)} 篇")
        for r in skipped_results:
            print(f"     {r.paper}")

    print(f"\n📝 将分析以下 {len(papers_to_run)} 篇论文:")
    for i, p in enumerate(papers_to_run, 1):
        print(f"  {i:2d}. [{p.category}] {get_paper_short_name(p.title)} ({p.venue} {p.year})")

    if args.dry_run:
        print("\n👀 [Dry Run] 不实际执行")
        return

    print(f"\n🚀 开始分析 (模型: {args.model}, 并行: {args.max_workers if not args.serial else 1}, 重试: {args.retry})\n")

    # 执行分析
    start_time = time.time()
    results: list[AnalysisResult] = []
    results.extend(skipped_results)

    try:
        if args.serial or len(papers_to_run) == 1:
            # 串行执行
            for i, paper in enumerate(papers_to_run):
                result = await analyze_paper(
                    paper=paper,
                    template_content=template_content,
                    model=args.model,
                    retry_count=args.retry,
                    state_file=state_file,
                    state=state,
                    state_lock=state_lock,
                    current_index=i,
                    total_count=len(papers_to_run),
                    start_time=start_time,
                )
                results.append(result)

                # 如果失败且不继续执行，则中断
                if result.status == "error" and not args.continue_on_error:
                    print(f"\n⚠️ 遇到错误，中断执行（使用 --continue-on-error 继续执行）")
                    break
        else:
            # 并行执行
            results.extend(await analyze_papers_parallel(
                papers=papers_to_run,
                template_content=template_content,
                model=args.model,
                max_workers=args.max_workers,
                retry_count=args.retry,
                state_file=state_file,
                state=state,
                start_time=start_time,
            ))

    except KeyboardInterrupt:
        print("\n\n⚠️ 用户中断，正在保存状态...")
        if state_file and state:
            save_state(state_file, state)
        print("✅ 状态已保存，可以使用 --resume 继续执行")
        sys.exit(1)

    # 生成汇总
    generate_summary(papers, results)

    # 统计结果
    success = sum(1 for r in results if r.status == "success")
    failed = sum(1 for r in results if r.status == "error")
    skipped = sum(1 for r in results if r.status == "skipped")
    total_elapsed = time.time() - start_time
    total_cost = sum(r.cost_usd or 0 for r in results)

    print(f"\n{'='*70}")
    print(f"📊 分析完成! ✅: {success}, ❌: {failed}, ⏭️: {skipped}")
    print(f"⏱️  总耗时: {total_elapsed / 60:.1f} 分钟")
    print(f"💰 总费用: ${total_cost:.4f}")
    print(f"{'='*70}")


if __name__ == "__main__":
    asyncio.run(main())
