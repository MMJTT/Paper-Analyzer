#!/usr/bin/env python3
"""
论文总结生成器（优化版）
1. 查找每篇论文的发表链接（会议/arXiv）
2. 用通俗语言总结核心工作（2-3句话）
生成统一的 markdown 文件

优化内容：
- 合并 API 调用（节省 50% 时间/费用）
- 添加缓存机制（支持断点续传）
- 简化文本清理逻辑
- 支持并发处理
"""

import re
import os
import json
import asyncio
import argparse
from pathlib import Path
from datetime import datetime
from typing import Optional


def setup_ccswitch_env():
    """从 ccswitch 配置加载环境变量"""
    settings_path = Path.home() / ".claude" / "settings.json"
    if settings_path.exists():
        try:
            with open(settings_path, "r", encoding="utf-8") as f:
                settings = json.load(f)
            env = settings.get("env", {})
            for key, value in env.items():
                if key not in os.environ:
                    os.environ[key] = value
            return env
        except Exception as e:
            print(f"[警告] 无法读取 ccswitch 配置: {e}")
    return {}


# 加载 ccswitch 配置
ccswitch_env = setup_ccswitch_env()

# Claude Agent SDK
from claude_agent_sdk import query, ClaudeAgentOptions


# 工作目录
WORK_DIR = Path(__file__).parent
LIST_FILE = WORK_DIR / "list.txt"
OUTPUT_FILE = WORK_DIR / "analysis" / "paper_summary.md"
CACHE_FILE = WORK_DIR / "analysis" / ".summary_cache.json"


def parse_paper_list(file_path: Path) -> dict:
    """解析论文列表，返回按分类组织的论文"""
    papers = {"Attacks": [], "Defenses": [], "Target Architectures": [], "Surveys and Studies": []}
    current_category = ""

    with open(file_path, "r", encoding="utf-8") as f:
        content = f.read()

    for line in content.split("\n"):
        line = line.strip()
        if not line:
            continue

        # 检测分类标题
        if line in papers:
            current_category = line
            continue

        # 匹配论文条目（数字编号 + 标题）
        numbered_match = re.match(r'^(\d+)[.\s]\s*(.+)', line)
        if numbered_match and current_category:
            papers[current_category].append(numbered_match.group(2).strip())

    return papers


def load_cache() -> dict:
    """加载缓存"""
    if CACHE_FILE.exists():
        try:
            return json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def save_cache(cache: dict):
    """保存缓存"""
    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    CACHE_FILE.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")


async def process_paper(title: str) -> dict:
    """一次性获取链接和总结（优化：合并两次 API 调用为一次）"""
    result = {
        "title": title,
        "url": "",
        "venue": "Unknown",
        "year": "Unknown",
        "summary": "暂无总结"
    }

    try:
        prompt = f"""请完成以下任务：

**论文标题**: {title}

任务 1: 使用 WebSearch 工具找到这篇论文的 arXiv 或会议链接
任务 2: 用通俗语言总结核心工作（2-3句话）

要求：
- 优先返回 arXiv 链接
- 总结只说这篇文章做了什么，不要介绍"已有研究的不足"
- 使用通俗易懂的语言

返回格式（严格按此格式，不要有其他内容）:
---
URL: [链接]
VENUE: [会议名称，如 arXiv/ICLR/ICML 等]
YEAR: [发表年份，如 2024]
SUMMARY: [2-3句话的总结]
---
"""

        response_text = ""
        async for message in query(
            prompt=prompt,
            options=ClaudeAgentOptions(
                allowed_tools=["WebSearch"],
                permission_mode="bypassPermissions",
                model="claude-haiku-4-5",
                cwd=str(WORK_DIR),
            )
        ):
            if hasattr(message, "content"):
                for block in message.content:
                    if hasattr(block, "text"):
                        response_text += block.text

        # 解析返回结果
        url_match = re.search(r'URL:\s*(https?://[^\s\n]+)', response_text)
        venue_match = re.search(r'VENUE:\s*([^\n]+)', response_text)
        year_match = re.search(r'YEAR:\s*(\d{4})', response_text)
        summary_match = re.search(r'SUMMARY:\s*(.+?)(?:---|\n\n|\Z)', response_text, re.DOTALL)

        if url_match:
            result["url"] = url_match.group(1).strip()
        if venue_match:
            result["venue"] = venue_match.group(1).strip()
        if year_match:
            result["year"] = year_match.group(1)
        if summary_match:
            result["summary"] = summary_match.group(1).strip()

    except Exception as e:
        result["summary"] = f"[处理失败: {e}]"

    return result


async def process_papers_parallel(papers: dict, max_workers: int = 3, cache: dict = None, use_cache: bool = True) -> list:
    """并发处理多篇论文"""
    if cache is None:
        cache = {}

    semaphore = asyncio.Semaphore(max_workers)
    results = []
    processed = 0
    total = sum(len(papers[cat]) for cat in papers)

    async def process_one(title: str) -> Optional[dict]:
        nonlocal processed
        processed += 1

        # 检查缓存
        if use_cache and title in cache:
            print(f"\n[{processed}/{total}] 缓存命中: {title[:50]}...")
            return cache[title]

        print(f"\n[{processed}/{total}] 处理中: {title[:50]}...")

        async with semaphore:
            result = await process_paper(title)
            # 更新缓存
            if use_cache:
                cache[title] = result
                save_cache(cache)
            return result

    # 按顺序处理所有论文（但并发执行）
    for category in ["Attacks", "Defenses", "Target Architectures", "Surveys and Studies"]:
        if not papers[category]:
            continue

        category_tasks = [process_one(title) for title in papers[category]]
        category_results = await asyncio.gather(*category_tasks, return_exceptions=True)

        for r in category_results:
            if isinstance(r, Exception):
                print(f"  [错误] {r}")
            elif r:
                results.append((category, r))

    return results


async def generate_summary_report(results: list, output_file: Path):
    """生成汇总报告"""
    output_file.parent.mkdir(parents=True, exist_ok=True)

    content = f"""# 论文汇总报告

生成时间: {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}

---

"""

    # 按分类组织
    categories = ["Attacks", "Defenses", "Target Architectures", "Surveys and Studies"]

    for category in categories:
        category_results = [r for cat, r in results if cat == category]
        if not category_results:
            continue

        content += f"\n## {category}\n\n"

        for r in category_results:
            venue_str = f"{r['venue']} {r['year']}" if r['venue'] != "Unknown" else r['year']
            url_str = r['url'] if r['url'] else f"[搜索](https://www.google.com/search?q={r['title']})"

            content += f"### {r['title']}\n\n"
            content += f"**发表**: {venue_str}  \n"
            content += f"**链接**: {url_str}\n\n"
            content += f"{r['summary']}\n\n"
            content += "---\n\n"

    # 写入文件
    with open(output_file, "w", encoding="utf-8") as f:
        f.write(content)

    print(f"\n报告已生成: {output_file}")


async def main():
    parser = argparse.ArgumentParser(
        description="论文汇总生成器（优化版）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  %(prog)s                          # 生成汇总报告（使用缓存）
  %(prog)s --no-cache               # 不使用缓存，重新处理所有论文
  %(prog)s --output custom.md       # 指定输出文件
  %(prog)s --workers 5              # 并发数设为 5（默认 3）
        """
    )
    parser.add_argument("--output", type=str, default=str(OUTPUT_FILE), help="输出文件路径")
    parser.add_argument("--list", type=str, default=str(LIST_FILE), help="论文列表文件")
    parser.add_argument("--workers", type=int, default=3, help="并发处理数（默认 3）")
    parser.add_argument("--no-cache", action="store_true", help="不使用缓存")
    parser.add_argument("--clear-cache", action="store_true", help="清空缓存后退出")
    args = parser.parse_args()

    # 处理清空缓存
    if args.clear_cache:
        if CACHE_FILE.exists():
            CACHE_FILE.unlink()
            print(f"缓存已清空: {CACHE_FILE}")
        else:
            print("缓存文件不存在")
        return

    # 显示配置
    base_url = ccswitch_env.get("ANTHROPIC_BASE_URL") or os.environ.get("ANTHROPIC_BASE_URL")
    if base_url:
        print(f"Base URL: {base_url}")

    # 加载缓存
    cache = {} if args.no_cache else load_cache()
    if cache:
        print(f"缓存已加载: {len(cache)} 篇论文")

    # 解析论文列表
    print("\n解析论文列表...")
    papers = parse_paper_list(Path(args.list))
    total = sum(len(papers[cat]) for cat in papers)
    print(f"共找到 {total} 篇论文")

    for cat in papers:
        if papers[cat]:
            print(f"  {cat}: {len(papers[cat])} 篇")

    print(f"\n开始生成汇总报告（并发数: {args.workers}）...\n")

    # 处理论文
    results = await process_papers_parallel(papers, max_workers=args.workers, cache=cache, use_cache=not args.no_cache)

    # 生成报告
    await generate_summary_report(results, Path(args.output))

    print(f"\n{'='*60}")
    print(f"完成! 报告已保存到: {args.output}")
    print(f"{'='*60}")


if __name__ == "__main__":
    asyncio.run(main())
