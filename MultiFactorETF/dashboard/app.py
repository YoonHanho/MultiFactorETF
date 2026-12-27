"""
MultiFactorETF Plotly Dash 대시보드 실행 래퍼 (`DashboardApp` 및 `get_dashboard`).

3줄 실행 인터페이스:
    import MultiFactorETF
    dashboard = MultiFactorETF.get_dashboard()
    dashboard.run()
"""

from __future__ import annotations

import socket
import sys
import threading
import webbrowser
from typing import Literal

import dash_bootstrap_components as dbc
from dash import Dash

from ..data_loader import DataLoader, SourceMode
from .callbacks import register_callbacks
from .callbacks_score import register_score_callbacks
from .layout import build_layout

ThemeMode = Literal["dark", "light"]
RunMode = Literal["auto", "inline", "external", "local"]

_SOURCE_LABELS: dict[str, str] = {
    "github": "GitHub Live",
    "local": "Local",
    "fallback": "Fallback",
}


def _is_notebook_environment() -> bool:
    """Google Colab 또는 Jupyter Notebook/Lab 인터랙티브 커널 여부를 감지합니다."""
    if "google.colab" in sys.modules:
        return True
    try:
        from IPython import get_ipython  # type: ignore[import-not-found]

        shell = get_ipython()
        if shell is not None and shell.__class__.__name__ == "ZMQInteractiveShell":
            return True
    except Exception:
        return False
    return False


def _find_available_port(host: str, preferred_port: int, max_tries: int = 20) -> int:
    """요청 포트가 사용 중이면 가용한 다음 포트를 탐색합니다."""
    for offset in range(max_tries):
        candidate = preferred_port + offset
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind((host, candidate))
                return candidate
            except OSError:
                continue
    return preferred_port


class DashboardApp:
    """Plotly Dash 기반 멀티팩터 ETF 4단계 자산배분 시뮬레이션 대시보드 래퍼."""

    def __init__(
        self,
        data_source: SourceMode = "auto",
        theme: ThemeMode = "dark",
        loader: DataLoader | None = None,
    ) -> None:
        if theme not in ("dark", "light"):
            raise ValueError(f"theme은 'dark' 또는 'light'여야 합니다 (입력: {theme}).")

        self.theme: ThemeMode = theme
        self.loader: DataLoader = loader or DataLoader(source=data_source)

        # 초기 메타데이터 사전 로드 (헤더 배지 및 MACRO 초기 상태 구성)
        self.macro_data = self.loader.load_macro_data()
        base_etf_df = self.loader.load_etf_scores("기본형")

        macro_src = self.loader.last_sources.get("macro", data_source)
        etf_src = self.loader.last_sources.get("etf_기본형", data_source)
        macro_label = _SOURCE_LABELS.get(macro_src, macro_src)
        etf_label = _SOURCE_LABELS.get(etf_src, etf_src)
        self.data_source_label = (
            macro_label if macro_label == etf_label else f"Macro: {macro_label} · ETF: {etf_label}"
        )
        self.etf_base_date = (
            str(base_etf_df["기준일자"].iloc[0])
            if "기준일자" in base_etf_df.columns and not base_etf_df.empty
            else "-"
        )

        stylesheet = dbc.themes.DARKLY if theme == "dark" else dbc.themes.FLATLY
        self.app = Dash(
            name="MultiFactorETF",
            external_stylesheets=[stylesheet],
            suppress_callback_exceptions=True,
            title="MultiFactorETF 통합 대시보드",
        )
        # Dash 4 dcc.Slider 입력 박스 사용 시 다크모드 가독성 보호 CSS
        self.app.index_string = self.app.index_string.replace(
            "</head>",
            "<style>"
            ".dash-slider-container input, .dash-slider-wrapper input {"
            "  color: #111827 !important;"
            "  background-color: #ffffff !important;"
            "  font-weight: 600 !important;"
            "  border: 1px solid #94a3b8 !important;"
            "}"
            "</style></head>",
        )
        self.app.layout = build_layout(
            macro_data=self.macro_data,
            data_source_label=self.data_source_label,
            etf_base_date=self.etf_base_date,
            theme=self.theme,
        )
        register_callbacks(self.app, self.loader, theme=self.theme)
        register_score_callbacks(self.app, self.loader, theme=self.theme)

    @property
    def server(self):
        """Flask WSGI 서버 인스턴스를 반환합니다."""
        return self.app.server

    def run(
        self,
        host: str = "127.0.0.1",
        port: int = 8050,
        mode: RunMode = "auto",
        open_browser: bool = True,
        debug: bool = False,
        jupyter_height: int = 850,
    ) -> None:
        """
        대시보드를 실행합니다 (최신 Dash 표준 `app.run()` 사용).

        - Colab / Jupyter 환경 자동 감지 시 `jupyter_mode="inline"`으로 셀 내부 렌더링
        - 로컬 Python 환경에서는 가용 포트를 확보하고 로컬 브라우저 자동 오픈
        """
        resolved_mode = mode
        if resolved_mode == "auto":
            resolved_mode = "inline" if _is_notebook_environment() else "local"

        if resolved_mode in ("inline", "external"):
            self.app.run(
                port=port,
                debug=debug,
                jupyter_mode=resolved_mode,
                jupyter_height=jupyter_height,
            )
            return

        actual_port = _find_available_port(host, port)
        url = f"http://{host}:{actual_port}"
        if open_browser and not debug:
            threading.Timer(1.0, webbrowser.open, args=[url]).start()

        print(f"[MultiFactorETF] 대시보드 실행 중: {url} (데이터 소스: {self.data_source_label})")
        self.app.run(host=host, port=actual_port, debug=debug)


def get_dashboard(
    data_source: SourceMode = "auto",
    theme: ThemeMode = "dark",
) -> DashboardApp:
    """
    도서 독자용 MultiFactorETF 4단계 자산배분 대시보드 인스턴스를 생성합니다.

    Example
    -------
    >>> import MultiFactorETF
    >>> dashboard = MultiFactorETF.get_dashboard()
    >>> dashboard.run()
    """
    return DashboardApp(data_source=data_source, theme=theme)
