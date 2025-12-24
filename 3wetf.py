# -*- coding: utf-8 -*-
def initialize(context):
    """
    初始化策略参数
    """
    # 方案1：精简到4个核心标的（推荐，每个标的约8750元）
    g.stocks = {
        '513500.XSHG': 0.30,   # 标普500
        '159509.XSHE': 0.30,   # 纳指科技
        '510300.XSHG': 0.25,   # 沪深300
        '159934.XSHE': 0.15    # 黄金
    }
    
    # 方案2：保持6个标的但调整权重（如需要可切换）
    # g.stocks = {
    #     '513500.XSHG': 0.25,   # 标普500
    #     '159509.XSHE': 0.25,   # 纳指科技
    #     '510300.XSHG': 0.20,   # 沪深300
    #     '159934.XSHE': 0.15,   # 黄金
    #     '513520.XSHG': 0.10,   # 日经ETF
    #     '513290.XSHG': 0.05    # 纳指生物
    # }
    g.cash_ratio = 0.1  # 每个标的分配的现金比例
    g.records = []      # 用于记录每个交易日的决策和操作

    # 每天 14:50 执行交易
    run_daily(trade, time='14:50')


def order_value_fix_lot(security, value):
    """
    将金额 value 转换为可交易的、100 股整数倍的数量，再下单。
    """
    price = get_current_data()[security].last_price
    if price <= 0:
        return 0

    # 计算股数并向下取整为 100 的倍数
    amount = int(value / price)
    amount = (amount // 100) * 100

    if amount <= 0:
        return 0

    order(security, amount)
    return amount


def order_sell_fix_lot(context, security, amount):
    """
    卖出指定数量的股票，数量向下取整为 100 的倍数。
    """
    if amount <= 0:
        return 0
    
    # 获取当前持仓
    position = context.portfolio.positions[security]
    available_amount = position.total_amount
    
    if available_amount <= 0:
        return 0
    
    # 向下取整为 100 的倍数
    sell_amount = (min(amount, available_amount) // 100) * 100
    
    if sell_amount <= 0:
        return 0
    
    order(security, -sell_amount)  # 负数表示卖出
    return sell_amount


def trade(context):
    """
    核心交易逻辑
    """
    for s, ratio in g.stocks.items():
        data = get_current_data()[s]
        price = data.last_price

        # 获取历史价格
        hist = get_price(
            s, count=150, end_date=context.current_dt,
            frequency='1d', fields=['close']
        )
        close = hist['close']

        # 计算均线判断趋势
        ma5 = close[-5:].mean()
        ma20 = close[-20:].mean()
        up_trend = ma5 > ma20

        # 估值因子
        low_120 = close[-120:].min()
        valuation_ratio = price / low_120
        if valuation_ratio < 1.15:
            factor = 3
        elif valuation_ratio < 1.30:
            factor = 1
        else:
            factor = 0

        # 回撤保护
        high_30 = close[-30:].max()
        drawdown = (price - high_30) / high_30

        # 获取当前持仓
        position = context.portfolio.positions[s]
        hold_amount = position.total_amount
        avg_cost = position.avg_cost if hold_amount > 0 else 0
        profit_ratio = (price - avg_cost) / avg_cost if avg_cost > 0 else 0

        # 默认操作
        action = 'hold'
        buy_value = 0
        buy_amount = 0
        sell_amount = 0

        # 卖出逻辑（优先判断，有持仓时才执行）
        if hold_amount > 0:
            # 条件1: 止盈（盈利超过20%，优先执行）
            if profit_ratio > 0.20:
                sell_amount = order_sell_fix_lot(context, s, hold_amount * 0.5)  # 止盈一半
                action = 'sell' if sell_amount > 0 else 'hold'
            # 条件2: 趋势反转且估值过高（下跌趋势且估值过高）
            elif not up_trend and valuation_ratio > 1.25:
                sell_amount = order_sell_fix_lot(context, s, hold_amount)
                action = 'sell' if sell_amount > 0 else 'hold'
            # 条件3: 回撤过大（超过10%）
            elif drawdown < -0.10:
                sell_amount = order_sell_fix_lot(context, s, hold_amount)
                action = 'sell' if sell_amount > 0 else 'hold'
            # 条件4: 趋势反转且盈利（下跌趋势且已有盈利，保护利润）
            elif not up_trend and profit_ratio > 0.03:
                sell_amount = order_sell_fix_lot(context, s, hold_amount * 0.3)  # 卖出30%
                action = 'sell' if sell_amount > 0 else 'hold'
        
        # 买入逻辑（如果没有卖出操作，允许加仓）
        if action == 'hold':
            if drawdown < -0.10:
                action = 'pause'  # 暂停买入
            elif up_trend and factor > 0:
                # 计算目标持仓价值
                target_value = context.portfolio.total_value * ratio
                current_value = hold_amount * price if hold_amount > 0 else 0
                need_value = target_value - current_value
                
                # 如果需要买入
                if need_value > 100:  # 至少100元才买入
                    base_value = min(context.portfolio.cash * ratio, need_value)
                    buy_value = base_value * factor
                    buy_amount = order_value_fix_lot(s, buy_value)
                    action = 'buy' if buy_amount > 0 else 'hold'

        # 记录每笔交易决策和账户状态
        g.records.append({
            'date': context.current_dt.date(),
            'symbol': s,
            'price': price,

            'ma5': round(ma5, 2),
            'ma20': round(ma20, 2),
            'up_trend': up_trend,

            'low_120': round(low_120, 2),
            'valuation_ratio': round(valuation_ratio, 3),

            'high_30': round(high_30, 2),
            'drawdown': round(drawdown, 3),

            'factor': factor,
            'action': action,

            'hold_amount': hold_amount,
            'avg_cost': round(avg_cost, 2) if avg_cost > 0 else 0,
            'profit_ratio': round(profit_ratio, 3) if avg_cost > 0 else 0,

            'buy_value': round(buy_value, 2),
            'buy_amount': buy_amount,
            'sell_amount': sell_amount,

            'cash': round(context.portfolio.cash, 2),
            'total_value': round(context.portfolio.total_value, 2)
        })


def after_trading_end(context):
    """
    每日收盘后汇总记录，可直接导出为 DataFrame 分析
    """
    import pandas as pd

    df = pd.DataFrame(g.records)
    df = df.sort_values(['date', 'symbol'])

    # 输出最近 30 条记录，便于回测观察
    log.info("\n" + df.tail(30).to_string())

    # 如果需要保存 CSV（可选）
    # df.to_csv('strategy_records.csv', index=False)