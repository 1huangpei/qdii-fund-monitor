#!/usr/bin/env python3
"""QDII database quality audit V1.5. Audit only; does not infer purchase eligibility."""
import json, os, argparse
from collections import Counter

def load(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)

def audit(folder, outdir):
    share_data=load(os.path.join(folder,'funds_shares.json'))
    master_data=load(os.path.join(folder,'funds_master.json'))
    candidate_data=load(os.path.join(folder,'candidates.json'))
    shares=share_data['records']; masters=master_data['records']; candidates=candidate_data['candidates']
    mapped={code for m in masters for code in m.get('share_codes',[])}
    share_codes={r['fund_code'] for r in shares}
    by_code={r['fund_code']:r for r in shares}
    ungrouped=[r for r in shares if r['fund_code'] not in mapped]
    duplicate_codes=[c for c,n in Counter(r['fund_code'] for r in shares).items() if n>1]
    master_extra=sorted(mapped-share_codes)
    flags=[]
    for r in shares:
        reasons=[]; code=r.get('fund_code',''); name=r.get('fund_name','')
        if r.get('index_type') in ('OTHER_NASDAQ','SP500_VARIANT'):
            reasons.append('非目标指数/指数变体，勿混入核心指数')
        if r.get('share_class')=='UNKNOWN': reasons.append('份额类别待确认')
        if r.get('currency')=='UNKNOWN': reasons.append('币种待确认')
        if r.get('market_type') in ('OTC_CANDIDATE','DUAL'): reasons.append('渠道待官方确认')
        if r.get('subscription_status') in ('SUSPENDED','CLOSED','UNKNOWN'): reasons.append('当前申购不可直接确认')
        if r.get('subscription_status')=='LIMITED': reasons.append('限额字段需核实，不能直接当每日额度')
        if not r.get('nav') or not r.get('nav_date'): reasons.append('净值或日期缺失')
        if code not in mapped: reasons.append('未归入主产品组')
        if reasons:
            flags.append({'fund_code':code,'fund_name':name,'index_type':r.get('index_type'),
                         'share_class':r.get('share_class'),'currency':r.get('currency'),
                         'market_type':r.get('market_type'),'subscription_status':r.get('subscription_status'),
                         'risk_flags':reasons})
    audit_report={
      'version':'1.5','source':'V1.4 JSON outputs','generated_from':share_data.get('generated_at'),
      'audit_note':'质量审查报告，不构成购买资格判断。指数、渠道、申购额度须通过基金官方资料/平台实时核实。',
      'summary':{
        'candidate_rows':len(candidates),'share_rows':len(shares),'product_groups':len(masters),
        'duplicate_fund_codes':len(duplicate_codes),'share_codes_missing_from_master':len(ungrouped),
        'master_codes_not_in_share_rows':len(master_extra),'risk_flagged_rows':len(flags),
        'counts_by_index_type':dict(Counter(r.get('index_type') for r in shares)),
        'counts_by_market_type':dict(Counter(r.get('market_type') for r in shares)),
        'counts_by_subscription_status':dict(Counter(r.get('subscription_status') for r in shares)),
        'counts_by_share_class':dict(Counter(r.get('share_class') for r in shares)),
        'counts_by_currency':dict(Counter(r.get('currency') for r in shares)),
      },
      'integrity_checks':{
        'share_codes_unique':not duplicate_codes,'duplicate_codes':duplicate_codes,
        'all_share_codes_present_in_master_groups':not ungrouped,
        'ungrouped_share_codes':[{'fund_code':r['fund_code'],'fund_name':r['fund_name'],'index_type':r.get('index_type'),'market_type':r.get('market_type')} for r in ungrouped],
        'master_codes_not_in_share_file':master_extra,
        'candidate_vs_share_row_count_matches':len(candidates)==len(shares),
      },
      'review_queue':flags,
      'purchase_screening_rules_proposed':[
        '仅NASDAQ100或标准SP500进入核心候选池；SP500_VARIANT和OTHER_NASDAQ隔离展示。',
        'OTC_CANDIDATE与DUAL必须官方渠道核验后才可确认场外申购。',
        'SUSPENDED/CLOSED/UNKNOWN不列为可买；LIMITED需确认具体额度及适用份额。',
        'UNKNOWN份额或币种不得自动生成购买建议。',
        'raw_limit_field等原始字段保持原样，未经来源定义核实不得视为每日申购额度。',
        '场内产品单独候补，溢价率实时核算；阈值未设置前不自动判定可买。'
      ]
    }
    os.makedirs(outdir,exist_ok=True)
    out=os.path.join(outdir,'funds_quality_audit_v1_5.json')
    with open(out,'w',encoding='utf-8') as f: json.dump(audit_report,f,ensure_ascii=False,indent=2)
    # Readable CSV queue for phone-friendly review
    csvpath=os.path.join(outdir,'review_queue_v1_5.csv')
    import csv
    with open(csvpath,'w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f); w.writerow(['基金代码','基金名称','指数分类','份额','币种','渠道分类','申购状态','审查原因'])
        for r in flags: w.writerow([r['fund_code'],r['fund_name'],r['index_type'],r['share_class'],r['currency'],r['market_type'],r['subscription_status'],'；'.join(r['risk_flags'])])
    return audit_report,out,csvpath

if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('--input',default='data'); p.add_argument('--output',default='data'); a=p.parse_args()
    report,out,csvp=audit(a.input,a.output)
    print('V1.5 audit complete')
    print(json.dumps(report['summary'],ensure_ascii=False,indent=2))
    print('Report:',out); print('Review queue:',csvp)
