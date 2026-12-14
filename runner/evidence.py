"""Backtest findings the site shows next to the rules, in one place so the brief and the home page say the same thing.

Source: Edge Lab v3.1, the owner's full run on point-in-time US stock data (development period 2005-2016 only; the 2017-2022
walk-forward data and the 2023+ holdout were not looked at). Every figure is per trade, after 0.25% cost each way.
No rule passed the first validation gate, so these are things to avoid, not proof that anything else makes money.
"""

SOURCE = "Edge Lab 回測（2005–2016 年，約 3,600 隻美股，每邊扣 0.25% 成本）"
SHORT = "做空形態每筆平均 −0.17R 至 −0.54R，空頭閘門開時也沒有改善"
BREAKOUT = "新高突破後翌日開市追入，每筆平均 −0.13R 至 −0.29R"
EARNINGS = "財報前 5 個交易日內入場，每筆平均比其他差約 0.06R"
RS = "RS 低於 80 的形態，每筆平均比 RS 80 或以上差約 0.09R"

SHORT_WATCH_ONLY = True        # the brief lists short setups as watch only; set False to let the short gate allow them again
EARN_DAYS = 5                  # trading days before results
RS_MIN = 80
