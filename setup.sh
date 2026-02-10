#!/bin/bash
# setup.sh - Paper Analyzer 环境设置脚本

set -e

echo "================================"
echo "Paper Analyzer 环境设置"
echo "================================"
echo ""

# 检查 Python 版本
echo "1. 检查 Python 版本..."
if ! command -v python3 &> /dev/null; then
    echo "错误: 未找到 python3，请先安装 Python 3.10+"
    exit 1
fi

PYTHON_VERSION=$(python3 --version | awk '{print $2}')
echo "   找到 Python $PYTHON_VERSION"

# 创建虚拟环境
echo ""
echo "2. 创建虚拟环境..."
if [ ! -d "venv" ]; then
    python3 -m venv venv
    echo "   虚拟环境已创建"
else
    echo "   虚拟环境已存在"
fi

# 激活虚拟环境
echo ""
echo "3. 激活虚拟环境..."
source venv/bin/activate

# 安装依赖
echo ""
echo "4. 安装 Python 依赖..."
pip install --upgrade pip
pip install -r requirements.txt

# 创建必要的目录
echo ""
echo "5. 创建必要的目录..."
mkdir -p analysis/C1_Attacks
mkdir -p analysis/C2_Defenses
mkdir -p analysis/C3_Target_Architectures
mkdir -p analysis/C4_Surveys_and_Studies
mkdir -p downloads

# 检查配置文件
echo ""
echo "6. 检查配置文件..."
if [ ! -f "config.json" ]; then
    echo "   创建默认配置文件..."
    cat > config.json << EOF
{
  "model": "claude-opus-4-5",
  "max_workers": 3,
  "retry_count": 2,
  "continue_on_error": false
}
EOF
else
    echo "   配置文件已存在"
fi

# 检查 API 配置
echo ""
echo "7. 检查 Claude API 配置..."
CLAUDE_CONFIG="$HOME/.claude/settings.json"
if [ ! -f "$CLAUDE_CONFIG" ]; then
    echo "   警告: 未找到 Claude API 配置文件"
    echo "   请创建 ~/.claude/settings.json 并添加您的 API Key:"
    echo ""
    echo "   {"
    echo "     \"env\": {"
    echo "       \"ANTHROPIC_AUTH_TOKEN\": \"your-api-key-here\""
    echo "     }"
    echo "   }"
else
    echo "   Claude API 配置已找到"
fi

# 完成
echo ""
echo "================================"
echo "设置完成！"
echo "================================"
echo ""
echo "使用方法:"
echo "  1. 激活虚拟环境: source venv/bin/activate"
echo "  2. 运行分析: python src/run_analyzer.py"
echo "  3. 生成汇总: python src/generate_summary.py"
echo ""
echo "如需退出虚拟环境，执行: deactivate"
