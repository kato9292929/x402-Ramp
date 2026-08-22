"""x402 x Ramp 会計台帳連携 PoC。

x402 の per-call 決済イベントを正規化し、複式仕訳・支出統制・月次突合まで通す最小構成。
Ramp 本体 API 連携はモック境界で止めている（README「モック境界」を参照）。
"""
from .models import ControlStatus, JournalLine, NormalizedEvent, Side  # noqa: F401

__version__ = "0.1.0"
