# US Stock Seasonality Analyzer

基于 Gradio 的美股季节性效应分析工具。

## Features

- 美股季节性事件库
- Event-driven analysis
- API 获取股票数据
- SPY/QQQ/DIA 收益比较
- SPY 年度 change 可视化图表
- Markdown 研究摘要展示
- 本地 change 缓存，减少重复 API 请求

## Tech Stack

- Python
- Gradio
- FastAPI API
- Pandas

## Project Structure

```text
us-stock-seasonality/
├── app.py
├── requirements.txt
├── README.md
├── .gitignore
```

## Requirements

Python 3.10+ is recommended.

## Installation

```bash
pip install -r requirements.txt
```

## Run

```bash
python app.py
```

Then open the local Gradio URL shown in the terminal.

## API Configuration

The app reads stock price data from a FastAPI backend. By default, it uses:

```text
http://192.168.0.17:8000
```

You can override it with the `API_BASE_URL` environment variable:

```bash
API_BASE_URL="http://your-api-host:8000" python app.py
```

On Windows PowerShell:

```powershell
$env:API_BASE_URL="http://your-api-host:8000"
python app.py
```

Expected API endpoints:

- `/api/stock-price-and-change-daily`
- `/api/stock-price-daily`

Required query parameters:

- `symbol`
- `from_`
- `to_`

## Notes

- Future or unfinished event windows are shown as `数据缺失`.
- Runtime cache is stored in `.seasonality_change_cache.json` and is ignored by Git.
- This project is for research and visualization only, not investment advice.
