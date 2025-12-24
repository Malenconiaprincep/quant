# -*- coding: utf-8 -*-
from jqdata import *

"""
策略：3万资金全球化混合配置 + 趋势择时版 (修复100股起购限制)
"""

def initialize(context):
    set_benchmark('000300.XSHG')
    set_option('use_real_price', True)
    log.set_level('order', 'error')
    
    set_order_cost(OrderCost(
        close_tax=0.001, 
        open_commission=0.0003, 
        close_commission=0.0003, 
        min_commission=5
    ), type='stock')
    
    # 策略参数
    g.stock_num = 3                
    g.market_cap_limit = 100       
    g.timing_index = '000852.XSHG' 
    
    g.etf_list = {
        '513100.XSHG': 0.10,       
        '513500.XSHG': 0.10,       
        '159934.XSHE': 0.10        
    }
    g.stock_weight = 0.7           
    
    run_daily(rebalance, time='open+31m')

def rebalance(context):
    # 每天都要检查大盘是否安全
    is_market_safe = check_market_safe(context)
    is_monday = context.current_dt.weekday() == 0
    is_empty = len(context.portfolio.positions) == 0

    # 1. 确定目标股票池
    if not is_market_safe:
        # 只要大盘不安全，不论周几，目标股票池都为空（即清仓股票）
        target_stocks = []
        if not is_empty:
            log.info("【风险预警】大盘跌破MA20，执行每日避险清仓")
    else:
        # 大盘安全的情况下
        if is_monday or is_empty:
            # 只有周一或者空仓时，才重新选股（实现每周调仓）
            target_stocks = get_target_stocks(context)
            log.info("【周一调仓】执行每周选股逻辑")
        else:
            # 周二到周五且大盘安全，保持现状，不进行选股
            return 

    # 2. 汇总所有目标（股票 + ETF）
    all_targets = target_stocks + list(g.etf_list.keys())
    
    # 3. 计算总可用价值
    total_value = context.portfolio.total_value * 0.95
    
    # 2. 卖出逻辑 (优先卖出不在目标列表的)
    current_positions = context.portfolio.positions
    for s in list(current_positions.keys()):
        if s not in all_targets:
            order_target(s, 0)
            log.info("卖出离场: %s" % s)

    # 3. 买入/调仓逻辑
    curr_data = get_current_data()
    
    # 股票部分
    if target_stocks:
        target_value_per_stock = (total_value * g.stock_weight) / g.stock_num
        for s in target_stocks:
            safe_order_target_value(context, s, target_value_per_stock)
            
    # ETF 部分
    for etf, ratio in g.etf_list.items():
        safe_order_target_value(context, etf, total_value * ratio)

def safe_order_target_value(context, security, target_value):
    """
    安全下单函数：处理100股整数倍及起购门槛
    """
    price = get_current_data()[security].last_price
    if price <= 0: return
    
    # 计算目标股数（向下取整为100的倍数）
    target_amount = int(target_value / price / 100) * 100
    
    current_amount = context.portfolio.positions[security].total_amount
    
    if target_amount != current_amount:
        # 如果是买入(增仓)，且目标不满100股，则无法开仓
        if target_amount < 100 and target_amount > 0:
            if current_amount == 0:
                log.warn("标的 %s 金额不足以买入100股(起购需约%.2f元)，跳过" % (security, price*100))
                return
            else:
                # 如果已有持仓但想调整到的目标太小，则维持现状或清仓
                return 
        
        # 执行下单
        order_target(security, target_amount)

def check_market_safe(context):
    h = get_price(g.timing_index, count=21, end_date=context.current_dt, frequency='1d', fields=['close'])
    ma20 = h['close'][:-1].mean()
    current_price = get_current_data()[g.timing_index].last_price
    return current_price > ma20

def get_target_stocks(context):
    all_stocks = get_all_securities(['stock']).index.tolist()
    curr_data = get_current_data()
    filtered_stocks = [
        s for s in all_stocks 
        if not curr_data[s].is_st and '退' not in curr_data[s].name
        and not s.startswith('688')
        and (context.current_dt.date() - get_security_info(s).start_date).days > 365
    ]
    df = get_fundamentals(query(valuation.code, valuation.market_cap).filter(
        valuation.code.in_(filtered_stocks), valuation.pe_ratio > 0
    ).order_by(valuation.market_cap.asc()).limit(g.market_cap_limit))
    if df.empty: return []
    candidate_list = df['code'].tolist()
    h = get_price(candidate_list, count=21, end_date=context.current_dt, frequency='1d', fields=['close'])['close']
    returns = (h.iloc[-1] - h.iloc[0]) / h.iloc[0]
    return returns.sort_values(ascending=False).head(g.stock_num).index.tolist()

def after_trading_end(context):
    log.info("当前总资产: %.2f" % context.portfolio.total_value)
