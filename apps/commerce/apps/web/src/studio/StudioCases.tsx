import {useEffect,useRef,useState} from 'react';
import {Alert,Button,Card,Empty,Form,Input,InputNumber,Modal,Select,Space,Table,Tag} from 'antd';
import {api,errorText} from '../api';
import type {Project,Sku} from './types';

type CaseRow={id:string;title:string;lessons:string;created_at:string;feedback_count:number;
 snapshot:{delivery:{sku_code:string;marketplace:string;language:string;delivered_count:number;total_slots:number};production_history?:{review_id:string;slot_number:number;decision:string;notes:string;created_at:string}[]}};
type Feedback={id:string;source:string;period_start:string;period_end:string;created_at:string;
 counts:{impressions:number|null;clicks:number|null;orders:number|null}};
type Detail=Omit<CaseRow,'feedback_count'>&{feedback:Feedback[];reusable_structure:{slots:{title:string;purpose:string;required_fact_keys:string[]}[]}};
type FeedbackInput={source:string;period_start:string;period_end:string;counts:Feedback['counts']};
const reviewLabels:Record<string,string>={passed:'通过',rework:'返工',insufficient_evidence:'证据不足'};

export function StudioCases({skus,disabled,onCreated}:{skus:Sku[];disabled:boolean;onCreated:(project:Project)=>Promise<void>}){
 const [rows,setRows]=useState<CaseRow[]>([]),[query,setQuery]=useState(''),[loading,setLoading]=useState(false);
 const [selected,setSelected]=useState<string>(),[detail,setDetail]=useState<Detail>();
 const [saving,setSaving]=useState(false),[error,setError]=useState<string>();
 const [reuseForm]=Form.useForm<{sku_id:string;title:string}>(),[feedbackForm]=Form.useForm<FeedbackInput>();
 const active=useRef(true),locked=useRef(false),listSequence=useRef(0),detailSequence=useRef(0);
 const listAbort=useRef<AbortController|null>(null),detailAbort=useRef<AbortController|null>(null),writeAbort=useRef<AbortController|null>(null);
 const reuseIntent=useRef<{input:string;key:string}|undefined>(undefined),feedbackIntent=useRef<{input:string;id:string}|undefined>(undefined);
 const refresh=async(search=query)=>{
  listAbort.current?.abort();const controller=new AbortController();listAbort.current=controller;
  const version=++listSequence.current;setLoading(true);
  try{const result=await api<{items:CaseRow[]}>('/studio/cases'+(search?'?q='+encodeURIComponent(search):''),{signal:controller.signal});
   if(active.current&&version===listSequence.current)setRows(result.items);
  }catch(cause){if(!controller.signal.aborted)throw cause}
  finally{if(active.current&&version===listSequence.current)setLoading(false)}
 };
 const show=async(id:string)=>{
  detailAbort.current?.abort();const controller=new AbortController();detailAbort.current=controller;
  const version=++detailSequence.current;setSelected(id);setDetail(undefined);setError(undefined);
  let value:Detail;
  try{value=await api<Detail>('/studio/cases/'+id,{signal:controller.signal})}
  catch(cause){if(controller.signal.aborted)return;throw cause}
  if(!active.current||controller.signal.aborted||version!==detailSequence.current)return;
  setDetail(value);reuseForm.setFieldsValue({sku_id:undefined,title:(value.title+' · 新项目').slice(0,255)});
 };
 useEffect(()=>{
  active.current=true;void refresh('').catch(cause=>{if(active.current)setError(errorText(cause))});
  return()=>{active.current=false;listAbort.current?.abort();detailAbort.current?.abort();writeAbort.current?.abort()};
 },[]);
 const run=async(action:(signal:AbortSignal)=>Promise<void>)=>{
  if(disabled||locked.current)return;locked.current=true;setSaving(true);setError(undefined);
  const controller=new AbortController();writeAbort.current=controller;
  try{await action(controller.signal)}catch(cause){if(active.current&&!controller.signal.aborted)setError(errorText(cause))}
  finally{locked.current=false;if(active.current)setSaving(false)}
 };
 const reuse=(value:{sku_id:string;title:string})=>run(async signal=>{
  if(!selected)return;
  const input=JSON.stringify({case:selected,...value});
  if(reuseIntent.current?.input!==input)reuseIntent.current={input,key:crypto.randomUUID()};
  const created=await api<Project>('/studio/cases/'+selected+'/reuse',{
   method:'POST',body:JSON.stringify(value),headers:{'Idempotency-Key':reuseIntent.current!.key},signal,
  },false);
  reuseIntent.current=undefined;
  if(active.current&&!signal.aborted){await onCreated(created);setSelected(undefined);setDetail(undefined)}
 });
 const saveFeedback=(value:FeedbackInput)=>run(async signal=>{
  if(!selected||!Object.values(value.counts||{}).some(count=>typeof count==='number'))throw Error('请至少填写一项实际指标，未知项留空。');
  const input=JSON.stringify({case:selected,...value});
  if(feedbackIntent.current?.input!==input)feedbackIntent.current={input,id:crypto.randomUUID()};
  await api('/studio/cases/'+selected+'/feedback',{
   method:'POST',body:JSON.stringify({...value,id:feedbackIntent.current!.id}),signal,
  },false);
  feedbackIntent.current=undefined;feedbackForm.resetFields();
  if(active.current&&!signal.aborted){await show(selected);await refresh()}
 });
 return <Card title="方案案例与人工反馈">
  <Space wrap><Input.Search aria-label="检索方案案例" placeholder="按标题或经验检索" value={query} onChange={event=>setQuery(event.target.value)} onSearch={value=>void refresh(value).catch(cause=>setError(errorText(cause)))}/>
   <Button onClick={()=>void refresh().catch(cause=>setError(errorText(cause)))} loading={loading}>刷新案例</Button></Space>
  <p>只复用套图结构；商品事实、图片与历史审核不从案例复制。列表最多显示200条，人工数据不代表已验证的营销效果。</p>
  {error&&<Alert type="error" showIcon message={error}/>}
  <Table<CaseRow> rowKey="id" dataSource={rows} loading={loading} pagination={{pageSize:10}} scroll={{x:650}} columns={[
   {title:'案例',dataIndex:'title'},{title:'来源SKU',render:(_,row)=>row.snapshot.delivery.sku_code},
   {title:'站点与语言',render:(_,row)=>row.snapshot.delivery.marketplace+' / '+row.snapshot.delivery.language},
   {title:'反馈',render:(_,row)=>row.feedback_count?<Tag>人工记录 {row.feedback_count} 条</Tag>:'暂无营销效果数据'},
   {title:'查看',render:(_,row)=><Button disabled={saving} onClick={()=>{feedbackForm.resetFields();void show(row.id).catch(cause=>setError(errorText(cause)))}}>查看与复用</Button>},
  ]}/>
  <Modal title="案例结构与来源记录" open={!!selected} width={850} footer={null} onCancel={()=>{if(!saving){detailAbort.current?.abort();setSelected(undefined);setDetail(undefined)}}}>
   {error&&<Alert type="error" showIcon message={error}/>}
   {!detail?<Empty description="正在读取案例"/>:<Space direction="vertical" style={{width:'100%'}}>
    <h3>{detail.title}</h3><p style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}>{detail.lessons}</p>
    {!!detail.snapshot.production_history?.length&&<details><summary>交付前制作与审核记录（最近200条以内）</summary>{detail.snapshot.production_history.map(item=><article key={item.review_id}><small>图{item.slot_number} · {reviewLabels[item.decision]||'待核对'} · {new Date(item.created_at).toLocaleString()}</small><p style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}>{item.notes}</p></article>)}</details>}
    <p>来源SKU：{detail.snapshot.delivery.sku_code}；本方案包含 {detail.reusable_structure.slots.length} 个图号。</p>
    <Alert type="info" showIcon message="新项目需要按目标SKU重新确认资料、策划、制作和审核；不会继承历史交付资格。"/>
    <Form form={reuseForm} layout="vertical" onFinish={reuse} disabled={disabled||saving}>
     <Form.Item name="sku_id" label="目标SKU" rules={[{required:true}]}><Select aria-label="案例复用目标SKU" options={skus.map(sku=>({value:sku.id,label:sku.code+' · '+sku.name}))}/></Form.Item>
     <Form.Item name="title" label="新项目标题" rules={[{required:true,whitespace:true,max:255}]}><Input aria-label="案例新项目标题" maxLength={255}/></Form.Item>
     <Button type="primary" htmlType="submit" loading={saving}>仅复用结构创建项目</Button>
    </Form>
    <h3>人工营销记录</h3>
    {!detail.feedback.length?<Empty description="暂无营销效果数据"/>:detail.feedback.map(entry=><article key={entry.id}>
     <p>{entry.period_start} 至 {entry.period_end} · 来源：{entry.source}</p>
     <p>曝光：{entry.counts.impressions??'未提供'}；点击：{entry.counts.clicks??'未提供'}；订单：{entry.counts.orders??'未提供'}</p>
     <small>人工记录 · {new Date(entry.created_at).toLocaleString()} · 未核验营销因果</small>
    </article>)}
    <Form form={feedbackForm} layout="vertical" onFinish={saveFeedback} disabled={disabled||saving}>
     <Form.Item name="source" label="来源或报告编号" rules={[{required:true,whitespace:true,max:1000}]}><Input maxLength={1000}/></Form.Item>
     <Space wrap><Form.Item name="period_start" label="统计开始日期" rules={[{required:true}]}><Input type="date"/></Form.Item><Form.Item name="period_end" label="统计结束日期" rules={[{required:true}]}><Input type="date"/></Form.Item></Space>
     <Space wrap>{([['impressions','曝光'],['clicks','点击'],['orders','订单']] as const).map(([key,label])=><Form.Item key={key} name={['counts',key]} label={label}><InputNumber min={0} max={1000000000000} precision={0}/></Form.Item>)}</Space>
     <p>只填写实际取得的数值；未知项留空。记录不会自动生成转化结论或胜出判断。</p>
     <Button htmlType="submit" loading={saving}>保存人工反馈</Button>
    </Form>
   </Space>}
  </Modal>
 </Card>;
}
