#!/usr/bin/env python3
"""QDII V1.6 conservative purchase-candidate screening. Not buy advice."""
import argparse, csv, json, os
from collections import Counter

def load_json(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)

def classify(r):
    idx=r.get('index_type','UNKNOWN')
    market=r.get('market_type','UNKNOWN')
    status=r.get('subscription_status','UNKNOWN')
    share=r.get('share_class','UNKNOWN')
    currency=r.get('currency','UNKNOWN')
    reasons=[]
    # Index scope first: variants and non-target indices are explicitly kept out.
    if idx not in ('NASDAQ100','SP500'):
        return 'EXCLUDED_NON_TARGET_INDEX', ['指数类别不属于标准NASDAQ100/SP500核心范围']
    # Availability status gate
    if status in ('SUSPENDED','CLOSED','UNKNOWN','EXCHANGE_TRADING'):
        if status=='EXCHANGE_TRADING':
            return 'EXCHANGE_BACKUP_PREMIUM_CHECK', ['场内产品；必须有实时溢价数据并通过阈值检查']
        return 'NOT_CURRENTLY_BUYABLE', ['暂停/封闭/申购状态未知，不能进入购买候选']
    if status=='LIMITED':
        reasons.append('限额申购；实际额度、日期、适用份额及渠道必须核实')
        if market=='OTC':
            return 'OTC_LIMITED_QUOTA_VERIFY', reasons
        if market=='OTC_CANDIDATE':
            reasons.append('场外渠道尚未官方确认')
            return 'OTC_CHANNEL_AND_QUOTA_VERIFY', reasons
        if market=='DUAL':
            reasons.append('双渠道属性尚需核实')
            return 'DUAL_CHANNEL_VERIFY', reasons
        if market=='EXCHANGE':
            return 'EXCHANGE_BACKUP_PREMIUM_CHECK', reasons+['场内溢价未检查']
        return 'CHANNEL_UNKNOWN_VERIFY', reasons+['渠道分类未知']
    # Future/open statuses may pass to verification-ready tiers, never auto-buy.
    if status in ('OPEN','NORMAL','SUBSCRIBABLE','AVAILABLE'):
        if share=='UNKNOWN' or currency=='UNKNOWN':
            reasons.append('份额或币种信息未知')
        if market=='OTC':
            reasons.append('已识别场外类型，但仍需实时核验官方申购状态/额度')
            return 'OTC_CORE_VERIFY_BEFORE_BUY', reasons
        if market=='OTC_CANDIDATE':
            return 'OTC_CHANNEL_VERIFY', ['疑似场外；需官方渠道确认后才可购买']
        if market=='DUAL':
            return 'DUAL_CHANNEL_VERIFY', ['LOF等可能双渠道产品，需分别确认申购渠道']
        if market=='EXCHANGE':
            return 'EXCHANGE_BACKUP_PREMIUM_CHECK', ['场内ETF候补；必须先检查实时溢价']
        return 'CHANNEL_UNKNOWN_VERIFY', ['渠道未知；不可自动推荐购买']
    return 'STATUS_UNRECOGNIZED_VERIFY', ['申购状态未识别，人工核验']

def run(indir,outdir):
    candidates=load_json(os.path.join(indir,'candidates.json'))
    shares=load_json(os.path.join(indir,'funds_shares.json'))['records']
    screened=[]
    for r in shares:
        tier,reasons=classify(r)
        screened.append({
            'fund_code':r.get('fund_code'), 'fund_name':r.get('fund_name'),
            'index_type':r.get('index_type'), 'share_class':r.get('share_class'),
            'currency':r.get('currency'), 'market_type':r.get('market_type'),
            'subscription_status':r.get('subscription_status'),
            'screening_tier':tier, 'reasons':reasons,
            'min_purchase_amount_raw':r.get('min_purchase_amount_raw'),
            'raw_limit_field':r.get('raw_limit_field'), 'raw_purchase_fee':r.get('raw_purchase_fee'),
            'nav':r.get('nav'), 'nav_date':r.get('nav_date'),
            'source_raw_row':r.get('raw_row')
        })
    summary=Counter(x['screening_tier'] for x in screened)
    result={
      'version':'1.6','source':'V1.4 cleaned fund_shares + candidates files',
      'generated_from':candidates.get('generated_at'),
      'warning':'筛选层仅做保守分类，不代表基金官方核验、实时可买或投资建议。场内产品没有实时溢价数据时绝不判定可买。',
      'rules':[
       '核心指数范围仅NASDAQ100与标准SP500；OTHER_NASDAQ及SP500_VARIANT隔离排除。',
       '暂停申购、封闭期、申购状态未知不进入购买候选。',
       '限额产品需要核实具体额度、时间、渠道和份额，raw_limit_field不直接视为每日额度。',
       'OTC_CANDIDATE与DUAL必须核实官方申购渠道。',
       '场内产品需获取实时溢价；缺失溢价数据则保持候补，不自动推荐。',
       '份额、币种未知时保留核验提醒。'
      ],
      'summary':{'input_share_rows':len(shares),'screened_rows':len(screened),'tier_counts':dict(summary)},
      'records':screened
    }
    os.makedirs(outdir,exist_ok=True)
    jsonout=os.path.join(outdir,'fund_purchase_screen_v1_6.json')
    with open(jsonout,'w',encoding='utf-8') as f: json.dump(result,f,ensure_ascii=False,indent=2)
    csvout=os.path.join(outdir,'fund_purchase_screen_v1_6.csv')
    with open(csvout,'w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f);w.writerow(['基金代码','基金名称','指数分类','份额','币种','渠道','申购状态','筛选等级','筛选原因'])
        for r in screened: w.writerow([r['fund_code'],r['fund_name'],r['index_type'],r['share_class'],r['currency'],r['market_type'],r['subscription_status'],r['screening_tier'],'；'.join(r['reasons'])])
    return result,jsonout,csvout

if __name__=='__main__':
    p=argparse.ArgumentParser(description='QDII V1.6 purchase candidate screening')
    p.add_argument('--input',default='data');p.add_argument('--output',default='data')
    a=p.parse_args();res,j,c=run(a.input,a.output)
    print('V1.6 screening complete')
    print(json.dumps(res['summary'],ensure_ascii=False,indent=2))
    print('JSON:',j);print('CSV:',c)
