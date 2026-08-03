from __future__ import annotations

import json
import os
from html import escape
from io import StringIO
from dataclasses import dataclass
from datetime import date, timedelta
from functools import lru_cache
from typing import Any
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import urlopen

import pandas as pd

try:
    import gradio as gr
except ImportError as exc:  # pragma: no cover - friendly startup failure
    raise SystemExit(
        "Gradio is not installed. Run: pip install -r requirements.txt"
    ) from exc

try:
    import pandas_market_calendars as mcal
except ImportError:  # pragma: no cover - app still works with approximate weekdays
    mcal = None


CURRENT_YEAR = date.today().year
YEARS = list(range(CURRENT_YEAR - 9, CURRENT_YEAR + 1))
API_BASE_URL = os.getenv("API_BASE_URL", "http://192.168.0.17:8000").rstrip("/")
DEFAULT_EVENT = "January Effect"
CACHE_FILE = os.path.join(os.path.dirname(__file__), ".seasonality_change_cache.json")

OUTPUT_COLUMNS = ["年份", "事件", "资产", "change", "时间窗口"]
CHART_COLUMNS = ["年份", "SPY change", "方向"]
ANALYSIS_CACHE: dict[str, tuple[str, pd.DataFrame, str]] = {}


def _load_change_cache() -> dict[str, str]:
    try:
        with open(CACHE_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(key): str(value) for key, value in data.items()}


CHANGE_CACHE: dict[str, str] = _load_change_cache()


def _save_change_cache() -> None:
    try:
        with open(CACHE_FILE, "w", encoding="utf-8") as file:
            json.dump(CHANGE_CACHE, file, ensure_ascii=False, indent=2, sort_keys=True)
    except OSError:
        pass


def _change_cache_key(asset: str, start: date, end: date) -> str:
    return f"{API_BASE_URL}|{asset}|{start:%Y-%m-%d}|{end:%Y-%m-%d}"


@dataclass(frozen=True)
class EventSpec:
    name: str
    start_date: str
    end_date: str
    assets: list[str]
    category: str
    sort_month: int
    visible: bool
    reason: str


EVENT_CATALOG: list[EventSpec] = [
    EventSpec(
        name="January Effect",
        start_date="YYYY-01-01",
        end_date="YYYY-01-31",
        assets=["IWM", "SPY", "QQQ", "DIA"],
        category="seasonal",
        sort_month=1,
        visible=True,
        reason="年末税损卖出结束后，资金在新年重新配置，小盘股和宽基指数可能出现阶段性回补。",
    ),
    EventSpec(
        name="Super Bowl Indicator",
        start_date="Super Bowl trading window start",
        end_date="Super Bowl trading window end",
        assets=["NKE", "KO", "DIS", "SPY", "QQQ", "DIA"],
        category="event",
        sort_month=2,
        visible=True,
        reason="超级碗集中广告、饮料消费和媒体关注，可能影响运动品牌、饮料和传媒相关资产的短期预期。",
    ),
    EventSpec(
        name="Sell in May",
        start_date="YYYY-05-01",
        end_date="YYYY-10-31",
        assets=["SPY", "QQQ", "DIA"],
        category="seasonal",
        sort_month=5,
        visible=True,
        reason="历史上美股夏季半年的风险回报常弱于冬季半年，可能与财报节奏、资金配置和假期流动性有关。",
    ),
    EventSpec(
        name="World Cup",
        start_date="World Cup event window start",
        end_date="World Cup event window end",
        assets=["NKE", "KO", "DIS", "SPY", "QQQ", "DIA"],
        category="event",
        sort_month=6,
        visible=True,
        reason="世界杯期间全球关注度集中在赛事上，部分交易员和投资者的注意力被分散，可能导致交易活跃度下降、盘中流动性变薄，并放大短窗口价格波动。",
    ),
    EventSpec(
        name="September Effect",
        start_date="YYYY-09-01",
        end_date="YYYY-09-30",
        assets=["SPY", "QQQ", "DIA"],
        category="seasonal",
        sort_month=9,
        visible=True,
        reason="9月常被视为美股历史上的相对弱月份，可能受到基金调仓、预算周期和风险事件集中的影响。",
    ),
    EventSpec(
        name="Thanksgiving Effect",
        start_date="Thanksgiving - 2 trading days",
        end_date="Thanksgiving + 2 trading days",
        assets=["SPY", "XLY", "QQQ", "DIA"],
        category="event",
        sort_month=11,
        visible=True,
        reason="感恩节前后交易日较少、流动性偏低，同时假日消费预期可能影响宽基和可选消费资产。",
    ),
    EventSpec(
        name="Black Friday / Cyber Monday",
        start_date="Thanksgiving + 1 trading day",
        end_date="YYYY-12-05",
        assets=["AMZN", "WMT", "TGT", "SPY", "QQQ", "DIA"],
        category="event",
        sort_month=11,
        visible=True,
        reason="黑五到网购季集中反映假日消费热度，零售商和电商相关资产容易受到销售预期影响。",
    ),
    EventSpec(
        name="Santa Claus Rally",
        start_date="Last 5 trading days of December",
        end_date="First 2 trading days of next January",
        assets=["SPY", "QQQ", "DIA"],
        category="seasonal",
        sort_month=12,
        visible=True,
        reason="年末流动性下降、机构调仓和节日前后风险偏好改善，可能放大指数短期反弹。",
    ),
    EventSpec(
        name="Weekend Effect",
        start_date="Friday close",
        end_date="Next Monday close",
        assets=["SPY", "QQQ", "DIA"],
        category="anomaly",
        sort_month=1,
        visible=False,
        reason="周末效应属于统计异常类，关注周五至下周一窗口的非交易日信息重定价。",
    ),
    EventSpec(
        name="Midweek Effect",
        start_date="Tuesday",
        end_date="Thursday",
        assets=["SPY", "QQQ", "DIA"],
        category="anomaly",
        sort_month=1,
        visible=False,
        reason="周中效应属于统计异常类，默认隐藏，仅作为统一事件库保留。",
    ),
]

EVENT_BY_NAME: dict[str, EventSpec] = {event.name: event for event in EVENT_CATALOG}
VISIBLE_EVENTS = [event.name for event in sorted(EVENT_CATALOG, key=lambda item: item.sort_month) if event.visible]

EVENT_DISPLAY_NAMES = {
    "January Effect": "January Effect（一月效应）",
    "Super Bowl Indicator": "Super Bowl Indicator（超级碗指标）",
    "Sell in May": "Sell in May（卖在五月）",
    "World Cup": "World Cup（世界杯行情）",
    "September Effect": "September Effect（九月效应）",
    "Thanksgiving Effect": "Thanksgiving Effect（感恩节效应）",
    "Black Friday / Cyber Monday": "Black Friday / Cyber Monday（黑五/网购季）",
    "Santa Claus Rally": "Santa Claus Rally（圣诞行情）",
    "Weekend Effect": "Weekend Effect（周末效应）",
    "Midweek Effect": "Midweek Effect（周中效应）",
}

EVENT_MARKET_IMPACTS = {
    "January Effect": "它的影响不是简单看多一月，而是提醒投资者年初风险偏好可能被重新定价，尤其要观察小盘股与SPY、QQQ、DIA这类宽基指数是否同步走强。",
    "Super Bowl Indicator": "它对大盘的影响偏情绪和消费链传导，不应被当作方向信号，更适合作为观察广告、饮料、传媒和宽基风险偏好的背景变量。",
    "Sell in May": "它的影响不是机械卖出，而是提示5月至10月这段弱势半年里，大盘收益补偿可能下降，仓位和风险预算需要更谨慎。",
    "World Cup": "它的影响更多来自赛事期间市场注意力被分流：交易员看球、交易参与度下降、流动性阶段性变薄，可能让SPY、QQQ、DIA和相关消费传媒资产在短窗口内更容易出现异常波动。",
    "September Effect": "它的影响在于提示九月是历史上更容易承压的月份，但这只是季节性先验，需要结合当时的市场广度、盈利和流动性确认。",
    "Thanksgiving Effect": "它的影响来自节日前后交易日减少和假日消费预期，通常表现为短窗口内宽基和消费资产的流动性驱动波动。",
    "Black Friday / Cyber Monday": "它的影响主要体现在零售和电商销售预期上，如果消费链表现强，可能改善可选消费板块并间接支撑大盘情绪。",
    "Santa Claus Rally": "它的影响在于年末风险偏好是否如期改善；若该窗口表现疲弱，常被视为对次年一月情绪偏弱的提醒，而不是单独交易信号。",
}

EVENT_WINDOW_LOGIC = {
    "January Effect": "窗口取每年1月第一个交易日至1月最后一个交易日，因为一月效应关注年初资金重新配置、税损卖出结束后的整月表现。",
    "Super Bowl Indicator": "窗口取超级碗比赛日前5个交易日至赛后2个交易日，用来覆盖赛前广告、消费预期和赛后情绪反应。",
    "Sell in May": "窗口取每年5月第一个交易日至10月最后一个交易日，因为该效应比较传统夏季半年与冬季半年的大盘表现差异。",
    "World Cup": "窗口取世界杯真实赛事区间，因为该事件的流动性和注意力影响主要发生在比赛进行期间；如果赛事窗口尚未结束，则不计算change，避免把未完成窗口或预测数据与历史真实数据混在一起。",
    "September Effect": "窗口取每年9月第一个交易日至9月最后一个交易日，因为该效应讨论的是9月这个自然月份的历史弱势。",
    "Thanksgiving Effect": "窗口取感恩节前2个交易日至后2个交易日，因为它关注节日前后的短期流动性变化和假日消费预期。",
    "Black Friday / Cyber Monday": "窗口取感恩节后第一个交易日至12月初，因为黑五和网购季销售预期通常在这段时间集中释放。",
    "Santa Claus Rally": "窗口取12月最后5个交易日至次年1月前2个交易日，因为圣诞行情定义上就是跨年短窗口的年末风险偏好反弹。",
}

EVENT_ALIASES = {
    "一月效应": "January Effect",
    "卖在五月": "Sell in May",
    "九月效应": "September Effect",
    "感恩节效应": "Thanksgiving Effect",
    "黑五/网购季": "Black Friday / Cyber Monday",
    "世界杯行情": "World Cup",
    "圣诞行情": "Santa Claus Rally",
    **{label: name for name, label in EVENT_DISPLAY_NAMES.items()},
}


@lru_cache(maxsize=64)
def _trading_days(start: date, end: date) -> list[date]:
    if start > end:
        return []
    if mcal is not None:
        try:
            nyse = mcal.get_calendar("NYSE")
            schedule = nyse.schedule(start_date=start, end_date=end)
            return [ts.date() for ts in schedule.index]
        except Exception:
            pass
    days = []
    current = start
    while current <= end:
        if current.weekday() < 5:
            days.append(current)
        current += timedelta(days=1)
    return days


def _month_end(year: int, month: int) -> date:
    if month == 12:
        return date(year, 12, 31)
    return date(year, month + 1, 1) - timedelta(days=1)


def _first_trading_day(year: int, month: int) -> date:
    days = _trading_days(date(year, month, 1), _month_end(year, month))
    return days[0] if days else date(year, month, 1)


def _last_trading_day(year: int, month: int) -> date:
    days = _trading_days(date(year, month, 1), _month_end(year, month))
    return days[-1] if days else _month_end(year, month)


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    current = date(year, month, 1)
    while current.weekday() != weekday:
        current += timedelta(days=1)
    return current + timedelta(days=7 * (n - 1))


def _thanksgiving(year: int) -> date:
    return _nth_weekday(year, 11, 3, 4)


SUPER_BOWL_DATES = {
    2017: date(2017, 2, 5),
    2018: date(2018, 2, 4),
    2019: date(2019, 2, 3),
    2020: date(2020, 2, 2),
    2021: date(2021, 2, 7),
    2022: date(2022, 2, 13),
    2023: date(2023, 2, 12),
    2024: date(2024, 2, 11),
    2025: date(2025, 2, 9),
    2026: date(2026, 2, 8),
}


def _trading_day_before(day: date, count: int) -> date:
    days = [d for d in _trading_days(day - timedelta(days=20), day - timedelta(days=1))]
    return days[-count] if len(days) >= count else day - timedelta(days=count)


def _trading_day_after(day: date, count: int) -> date:
    days = [d for d in _trading_days(day + timedelta(days=1), day + timedelta(days=20))]
    return days[count - 1] if len(days) >= count else day + timedelta(days=count)


def _format_window(start: date, end: date) -> str:
    return f"{start:%Y-%m-%d} ~ {end:%Y-%m-%d}"


def normalize_event_name(event: str) -> str:
    return EVENT_ALIASES.get(event, event)


def window_for_event(event: str, year: int) -> tuple[date, date] | None:
    event = normalize_event_name(event)
    if event == "January Effect":
        return _first_trading_day(year, 1), _last_trading_day(year, 1)
    if event == "Super Bowl Indicator":
        super_bowl = SUPER_BOWL_DATES.get(year)
        if super_bowl is None:
            return None
        return _trading_day_before(super_bowl, 5), _trading_day_after(super_bowl, 2)
    if event == "Sell in May":
        return _first_trading_day(year, 5), _last_trading_day(year, 10)
    if event == "World Cup":
        windows = {
            2022: (date(2022, 11, 20), date(2022, 12, 18)),
            2026: (date(2026, 6, 11), date(2026, 7, 19)),
        }
        return windows.get(year)
    if event == "September Effect":
        return _first_trading_day(year, 9), _last_trading_day(year, 9)
    if event == "Thanksgiving Effect":
        holiday = _thanksgiving(year)
        return _trading_day_before(holiday, 2), _trading_day_after(holiday, 2)
    if event == "Black Friday / Cyber Monday":
        holiday = _thanksgiving(year)
        return _trading_day_after(holiday, 1), date(year, 12, 5)
    if event == "Santa Claus Rally":
        dec_days = _trading_days(date(year, 12, 1), date(year, 12, 31))
        jan_days = _trading_days(date(year + 1, 1, 1), date(year + 1, 1, 15))
        if len(dec_days) >= 5 and len(jan_days) >= 2:
            return dec_days[-5], jan_days[1]
        return None
    if event == "Weekend Effect":
        return _first_trading_day(year, 1), _last_trading_day(year, 12)
    if event == "Midweek Effect":
        return _first_trading_day(year, 1), _last_trading_day(year, 12)
    return None


def years_for_event(event: str) -> list[int]:
    event = normalize_event_name(event)
    if event == "World Cup":
        return [2022, 2026]
    return YEARS


def _api_get(endpoint: str, params: dict[str, str]) -> Any:
    url = f"{API_BASE_URL}{endpoint}?{urlencode(params)}"
    try:
        with urlopen(url, timeout=3) as response:
            body = response.read().decode("utf-8")
    except URLError as exc:
        raise
    return _parse_response_text(body)


def _parse_response_text(response_text: str) -> Any:
    data: Any
    try:
        data = json.loads(response_text)
    except Exception:
        try:
            data = pd.read_csv(StringIO(response_text))
        except Exception:
            return None
    return data


def _unwrap_payload(payload: Any) -> Any:
    current = payload
    seen_ids: set[int] = set()
    while isinstance(current, dict) and id(current) not in seen_ids:
        seen_ids.add(id(current))
        for key in ("data", "result", "detail"):
            if key in current:
                current = current[key]
                break
        else:
            return current
    return current


def _records_from_dataframe(data: pd.DataFrame) -> list[dict[str, Any]]:
    return data.to_dict(orient="records")


def _extract_records(payload: Any) -> list[dict[str, Any]]:
    payload = _unwrap_payload(payload)
    if payload is None:
        return []
    if isinstance(payload, str):
        parsed = _parse_response_text(payload)
        if parsed is payload:
            return []
        return _extract_records(parsed)
    if isinstance(payload, pd.DataFrame):
        return _records_from_dataframe(payload)
    if isinstance(payload, list):
        if all(isinstance(item, dict) for item in payload):
            return payload
        return [{"close": item} for item in payload]
    if not isinstance(payload, dict):
        return []
    for key in ("close", "prices", "data", "result", "detail", "results", "items"):
        value = payload.get(key)
        if isinstance(value, list):
            if key in {"close", "prices", "data"} and not all(
                isinstance(item, dict) for item in value
            ):
                return [{"close": item} for item in value]
            return [item for item in value if isinstance(item, dict)]
        if isinstance(value, dict):
            nested = _extract_records(value)
            if nested:
                return nested
        if isinstance(value, pd.DataFrame):
            return _records_from_dataframe(value)
    if any(key in payload for key in ("close", "Close", "adj_close", "adjClose", "price")):
        return [payload]
    return []


def _close_from_record(record: dict[str, Any]) -> float | None:
    for key in ("close", "Close", "adj_close", "adjClose", "adj_close_price", "price"):
        value = record.get(key)
        if value is None:
            continue
        try:
            return float(value)
        except (TypeError, ValueError):
            continue
    return None


def _record_sort_key(record: dict[str, Any]) -> str:
    for key in ("date", "trade_date", "datetime", "timestamp", "time"):
        value = record.get(key)
        if value is not None:
            return str(value)
    return ""


def _change_from_records(records: list[dict[str, Any]]) -> str | None:
    priced = [(record, _close_from_record(record)) for record in records]
    priced = [(record, close) for record, close in priced if close is not None]
    if len(priced) < 2:
        return None
    priced.sort(key=lambda item: _record_sort_key(item[0]))
    first_close = priced[0][1]
    last_close = priced[-1][1]
    if first_close == 0:
        return None
    change = (last_close / first_close - 1) * 100
    return f"{change:+.2f}%"


def fetch_change(
    asset: str,
    start: date,
    end: date,
    unavailable_endpoints: set[str] | None = None,
) -> str:
    cache_key = _change_cache_key(asset, start, end)
    cached_change = CHANGE_CACHE.get(cache_key)
    if cached_change is not None:
        return cached_change

    params = {
        "symbol": asset,
        "from_": f"{start:%Y-%m-%d}",
        "to_": f"{end:%Y-%m-%d}",
    }
    endpoints = (
        "/api/stock-price-and-change-daily",
        "/api/stock-price-daily",
    )
    for endpoint in endpoints:
        if unavailable_endpoints is not None and endpoint in unavailable_endpoints:
            continue
        try:
            records = _extract_records(_api_get(endpoint, params))
            change = _change_from_records(records)
            if change is not None:
                CHANGE_CACHE[cache_key] = change
                _save_change_cache()
                return change
        except (OSError, URLError, TimeoutError):
            if unavailable_endpoints is not None:
                unavailable_endpoints.add(endpoint)
            continue
        except (json.JSONDecodeError, ValueError):
            continue
    return "数据缺失"


def event_display_name(event: str) -> str:
    return EVENT_DISPLAY_NAMES.get(event, event)


def _percent_text_to_float(value: str) -> float | None:
    if not isinstance(value, str) or not value.endswith("%"):
        return None
    try:
        return float(value.removesuffix("%"))
    except ValueError:
        return None


def _profit_loss_summary(df: pd.DataFrame) -> str:
    if df.empty or "change" not in df:
        return "当前没有有效 change 数据，暂时无法判断该事件窗口的总体盈亏。"

    changes = [
        value
        for value in (_percent_text_to_float(change) for change in df["change"].astype(str))
        if value is not None
    ]
    if not changes:
        return "当前没有有效 change 数据，暂时无法判断该事件窗口的总体盈亏。"

    average_change = sum(changes) / len(changes)
    positive_count = sum(1 for value in changes if value > 0)
    negative_count = sum(1 for value in changes if value < 0)
    win_rate = positive_count / len(changes) * 100
    direction = "总体盈利" if average_change > 0 else "总体亏损" if average_change < 0 else "总体持平"
    return (
        f"本次样本中共有 {len(changes)} 条有效 change，"
        f"正收益 {positive_count} 条、负收益 {negative_count} 条，"
        f"正收益占比 {win_rate:.0f}%，平均 change 为 {average_change:+.2f}%。"
        f"按平均值看，该事件窗口在当前回测范围内{direction}。"
    )


def event_analysis_text(event: str, df: pd.DataFrame) -> str:
    event = normalize_event_name(event)
    event = event if event in EVENT_BY_NAME else DEFAULT_EVENT
    display_name = event_display_name(event)

    return (
        f"**{display_name}**：{EVENT_BY_NAME[event].reason}\n\n"
        f"**事件影响：**{EVENT_MARKET_IMPACTS.get(event, EVENT_BY_NAME[event].reason)}\n\n"
        f"**时间窗口逻辑：**{EVENT_WINDOW_LOGIC.get(event, '该事件使用预先定义的日历窗口。')}\n\n"
        f"**结合 change 的总体盈亏：**{_profit_loss_summary(df)}"
    )


def chart_data_from_rows(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame(columns=CHART_COLUMNS)

    spy_rows = df[df["资产"] == "SPY"].copy()
    chart_rows = []
    for _, row in spy_rows.iterrows():
        change = _percent_text_to_float(str(row.get("change", "")))
        chart_rows.append(
            {
                "年份": str(row.get("年份", "")),
                "SPY change": change,
                "方向": "数据缺失" if change is None else "正收益" if change >= 0 else "负收益",
            }
        )
    return pd.DataFrame(chart_rows, columns=CHART_COLUMNS)


def chart_html_from_rows(df: pd.DataFrame) -> str:
    chart_df = chart_data_from_rows(df)
    if chart_df.empty:
        return (
            "<div style='padding:16px;border:1px solid #e5e7eb;border-radius:8px;"
            "color:#6b7280;'>SPY change 图表暂无有效数据。</div>"
        )

    valid_values = [float(value) for value in chart_df["SPY change"] if pd.notna(value)]
    if not valid_values:
        return (
            "<div style='padding:16px;border:1px solid #e5e7eb;border-radius:8px;"
            "color:#6b7280;'>SPY change 图表暂无有效数据。</div>"
        )
    values = valid_values
    max_abs = max(max(abs(value) for value in values), 1)
    positive_height = 150
    negative_height = 95
    bars_html = []
    for _, row in chart_df.iterrows():
        year = escape(str(row["年份"]))
        raw_value = row["SPY change"]
        if pd.isna(raw_value):
            color = "#9CA3AF"
            label = "缺失"
            bar_html = f"""
                <div style="height:{positive_height}px;display:flex;align-items:flex-end;justify-content:center;">
                    <div style="width:34px;height:4px;background:{color};border-radius:4px;"></div>
                </div>
                <div style="height:{negative_height}px;"></div>
            """
        else:
            value = float(raw_value)
            color = "#2563EB" if value >= 0 else "#F59E0B"
            height = max(abs(value) / max_abs * positive_height, 4)
            label = f"{value:+.2f}%"
            if value >= 0:
                bar_html = f"""
                    <div style="height:{positive_height}px;display:flex;align-items:flex-end;justify-content:center;">
                        <div style="width:34px;height:{height:.1f}px;background:{color};border-radius:4px 4px 0 0;"></div>
                    </div>
                    <div style="height:{negative_height}px;"></div>
                """
            else:
                bar_html = f"""
                    <div style="height:{positive_height}px;"></div>
                    <div style="height:{negative_height}px;display:flex;align-items:flex-start;justify-content:center;">
                        <div style="width:34px;height:{height:.1f}px;background:{color};border-radius:0 0 4px 4px;"></div>
                    </div>
                """
        bars_html.append(
            f"""
            <div style="width:64px;display:flex;flex-direction:column;align-items:center;">
                <div style="height:22px;font-size:12px;font-weight:700;color:{color};">{label}</div>
                {bar_html}
                <div style="font-size:12px;color:#374151;margin-top:8px;">{year}</div>
            </div>
            """
        )

    return f"""
    <div style="border:1px solid #e5e7eb;border-radius:8px;padding:16px;background:#ffffff;">
        <div style="font-weight:700;font-size:16px;margin-bottom:4px;color:#111827;">SPY change by event window</div>
        <div style="font-size:12px;color:#6b7280;margin-bottom:14px;">横轴为年份，纵轴为该事件窗口内 SPY 的 change；蓝色为正收益，橙色为负收益，灰色为数据缺失。</div>
        <div style="position:relative;overflow-x:auto;padding:8px 0 4px;">
            <div style="position:absolute;left:0;right:0;top:{positive_height + 30}px;border-top:1px solid #9ca3af;"></div>
            <div style="display:flex;gap:14px;align-items:flex-start;min-width:max-content;">{''.join(bars_html)}</div>
        </div>
    </div>
    """


def build_rows(event: str) -> list[dict[str, str | int]]:
    event = normalize_event_name(event)
    event = event if event in EVENT_BY_NAME else DEFAULT_EVENT
    spec = EVENT_BY_NAME[event]
    assets = spec.assets
    rows: list[dict[str, str | int]] = []
    unavailable_endpoints: set[str] = set()
    today = date.today()

    for year in years_for_event(event):
        window = window_for_event(event, year)
        if window is None:
            start = end = date(year, 1, 1)
            window_text = "数据缺失"
        else:
            start, end = window
            window_text = _format_window(start, end)
        is_incomplete_window = window is not None and end > today

        for asset in assets:
            change = (
                "数据缺失"
                if window is None or is_incomplete_window
                else fetch_change(asset, start, end, unavailable_endpoints)
            )
            rows.append(
                {
                    "年份": year,
                    "事件": event_display_name(event),
                    "资产": asset,
                    "change": change,
                    "时间窗口": window_text,
                }
            )

    if rows:
        return rows

    return [
        {
            "年份": "",
            "事件": event_display_name(event),
            "资产": "SPY",
            "change": "数据缺失",
            "时间窗口": "数据缺失",
        }
    ]


def analyze(event: str):
    event = normalize_event_name(event or DEFAULT_EVENT)
    event = event if event in EVENT_BY_NAME else DEFAULT_EVENT
    cached = ANALYSIS_CACHE.get(event)
    if cached is not None:
        text, df, chart_html = cached
        return text, df.copy(), chart_html

    try:
        df = pd.DataFrame(build_rows(event), columns=OUTPUT_COLUMNS)
        chart_html = chart_html_from_rows(df)
        text = event_analysis_text(event, df)
        ANALYSIS_CACHE[event] = (text, df.copy(), chart_html)
        return text, df, chart_html
    except Exception as exc:  # pragma: no cover - defensive UI boundary
        df = pd.DataFrame(
            [
                {
                    "年份": "",
                    "事件": event_display_name(event),
                    "资产": "SPY",
                    "change": "数据缺失",
                    "时间窗口": "数据缺失",
                }
            ],
            columns=OUTPUT_COLUMNS,
        )
        chart_html = chart_html_from_rows(df)
        text = event_analysis_text(event, df)
        ANALYSIS_CACHE[event] = (text, df.copy(), chart_html)
        return text, df, chart_html


with gr.Blocks(title="Calendar-based Event-driven US equity seasonality system") as demo:
    event_input = gr.Dropdown(
        choices=[(event_display_name(event), event) for event in VISIBLE_EVENTS],
        value=DEFAULT_EVENT,
        label="event",
    )
    run_button = gr.Button("generate", variant="primary")
    output_context = gr.Markdown(value=event_analysis_text(DEFAULT_EVENT, pd.DataFrame(columns=OUTPUT_COLUMNS)))
    output_chart = gr.HTML(value=chart_html_from_rows(pd.DataFrame(columns=OUTPUT_COLUMNS)))
    output_table = gr.Dataframe(label="历史回测明细", wrap=True)

    run_button.click(
        fn=analyze,
        inputs=[event_input],
        outputs=[output_context, output_table, output_chart],
    )
    event_input.change(
        fn=analyze,
        inputs=[event_input],
        outputs=[output_context, output_table, output_chart],
    )
    demo.load(
        fn=analyze,
        inputs=[event_input],
        outputs=[output_context, output_table, output_chart],
    )


if __name__ == "__main__":
    demo.launch()
