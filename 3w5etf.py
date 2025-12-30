# -*- coding: utf-8 -*-
from jqdata import *

"""
策略：3万资金股票小市值动量轮动策略
1. 目标资金：30,000 RMB
2. 选股池：全A股（剔除ST、退市、上市不满1年、科创板）
3. 选股逻辑：
   - 首先筛选市值最小的前100只股票（PE > 0）
   - 然后在其中选取过去20个交易日涨幅最高的前3只
4. 调仓频率：每周第一个交易日（通常为周一）调仓
5. 风险控制：等权持仓，自动处理100股整数倍
"""

def initialize(context):
    # 基础设置
    set_benchmark('000300.XSHG')  # 设置沪深300为基准
    set_option('use_real_price', True)  # 使用真实价格
    log.set_level('order', 'error')  # 仅显示错误级别的订单日志
    
    # 设置佣金/印花税 (针对3w小资金，注意最低5元佣金)
    set_order_cost(OrderCost(
        close_tax=0.001, 
        open_commission=0.0003, 
        close_commission=0.0003, 
        min_commission=5
    ), type='stock')
    
    # 策略全局参数
    g.stock_num = 3              # 最大持仓数量（3只，每只约1w）
    g.market_cap_limit = 100     # 市值初筛池大小
    g.momentum_window = 20       # 动量参考周期（天）
    
    # 定时任务：每周一 09:30 执行调仓
    run_weekly(rebalance, weekday=1, time='10:00')

def rebalance(context):
    """
    核心调仓函数
    """
    # 1. 获取目标股票列表
    target_list = get_target_list(context)
    
    # 2. 卖出逻辑
    # 获取当前持仓
    current_positions = context.portfolio.positions
    curr_data = get_current_data()
    
    for stock in list(current_positions.keys()):
        # 如果当前持仓不在目标列表，或者股票状态异常（退市等），则全卖
        if stock not in target_list:
            position = current_positions[stock]
            # 检查持仓数量：如果持仓不足100股，A股无法卖出，只能保留
            if position.total_amount >= 100:
                order_target(stock, 0)
                log.info("卖出股票: %s (持仓: %d股)" % (stock, position.total_amount))
            else:
                log.warning("股票 %s 持仓不足100股(%d股)，无法卖出，保留持仓" % (stock, position.total_amount))
            
    # 3. 买入/调仓逻辑
    if not target_list:
        log.info("本日无可选目标股票")
        return
        
    # 计算目标每只股票的分配金额
    # 预留 5% 现金作为手续费缓冲和取整余地（3w * 95% / 3 = 9500/只）
    total_value = context.portfolio.total_value * 0.95
    target_value_per_stock = total_value / g.stock_num
    
    for stock in target_list:
        # 排除无法买入的情况（停牌、涨停）
        if curr_data[stock].paused:
            log.info("股票 %s 停牌，跳过" % stock)
            continue
        if curr_data[stock].last_price >= curr_data[stock].high_limit:
            log.info("股票 %s 涨停，无法买入" % stock)
            continue
        
        # 检查目标金额是否足够买入至少100股
        # 考虑手续费，需要至少能买入100股
        current_price = curr_data[stock].last_price
        min_value_needed = current_price * 100 * 1.001  # 100股 + 0.1%手续费缓冲
        
        if target_value_per_stock < min_value_needed:
            log.warning("股票 %s 目标金额 %.2f 不足以买入100股(需要至少 %.2f)，跳过" % 
                       (stock, target_value_per_stock, min_value_needed))
            continue
            
        # 执行调仓：JQ的 order_target_value 会自动处理 100 股整数倍
        # 3w资金下，这步会自动平衡各股权重
        order_target_value(stock, target_value_per_stock)
        log.info("调整持仓: %s (目标金额: %.2f)" % (stock, target_value_per_stock))

def get_target_list(context):
    """
    选股逻辑实现
    """
    # 1. 基础股票池：全A股
    all_stocks = get_all_securities(['stock']).index.tolist()
    
    # 2. 过滤掉：ST、退市、次新股、科创板
    # 3w资金不建议碰波动极大的科创板，且门槛较高
    # 注：允许买入创业板（300开头的股票）
    curr_data = get_current_data()
    filtered_stocks = [
        s for s in all_stocks 
        if not curr_data[s].is_st 
        and '退' not in curr_data[s].name
        and not s.startswith('688') # 仅剔除科创板，保留创业板
        and (context.current_dt.date() - get_security_info(s).start_date).days > 365
    ]
    
    # 3. 财务初筛：市值最小的前 100 只，且 PE > 0 (排除亏损股)
    df = get_fundamentals(query(
        valuation.code,
        valuation.market_cap
    ).filter(
        valuation.code.in_(filtered_stocks),
        valuation.pe_ratio > 0
    ).order_by(
        valuation.market_cap.asc()
    ).limit(g.market_cap_limit))
    
    if df.empty:
        return []
        
    candidate_list = df['code'].tolist()
    
    # 4. 动量筛选：计算过去 momentum_window 天的收益率
    # 获取历史价格（包含今天，所以 count 取 window + 1）
    h = get_price(candidate_list, count=g.momentum_window + 1, end_date=context.current_dt, frequency='1d', fields=['close'])['close']
    
    # 计算涨幅
    returns = (h.iloc[-1] - h.iloc[0]) / h.iloc[0]
    
    # 取涨幅最高的前 N 只股票
    target_list = returns.sort_values(ascending=False).head(g.stock_num).index.tolist()
    
    return target_list

def after_trading_end(context):
    """
    每日收盘后记录
    """
    log.info("今日持仓总价值: %.2f" % context.portfolio.positions_value)
    log.info("当前可用现金: %.2f" % context.portfolio.available_cash)
    log.info("---------------------------------------------")

