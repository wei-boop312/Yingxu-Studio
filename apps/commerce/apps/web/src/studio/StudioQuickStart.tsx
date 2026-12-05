import {useEffect,useRef,useState} from 'react';
import {Alert,Button,Form,Input,Modal,Radio} from 'antd';
import {ArrowRightIcon, LayersIcon} from '@radix-ui/react-icons';
import {ApiError,errorText,post} from '../api';
import type {Project} from './types';

type StartBody={name:string;target:'amazon_us'|'temu_us'|'ozon_ru';template:'sop10'|'detail6'};
type Pending={key:string;body:StartBody};
export function StudioQuickStart({open,owner,onCancel,onCreated}:{open:boolean;owner:string;onCancel:()=>void;onCreated:(project:Project)=>void}){
 const [form]=Form.useForm<StartBody>();
 const [busy,setBusy]=useState(false),[error,setError]=useState<string>(),[recovering,setRecovering]=useState(false),[storageError,setStorageError]=useState(false);
 const pending=useRef<Pending|null>(null),inflight=useRef(false);
 const storageKey='yingxu.project-start.'+owner;
 useEffect(()=>{if(!open)return;try{const raw=localStorage.getItem(storageKey);if(raw){const value=JSON.parse(raw) as Pending;if(typeof value.key!=='string'||!value.body||typeof value.body.name!=='string'||!['amazon_us','temu_us','ozon_ru'].includes(value.body.target)||!['sop10','detail6'].includes(value.body.template))throw Error('创建记录格式不正确');pending.current=value;form.setFieldsValue(value.body);setRecovering(true);}else{pending.current=null;setRecovering(false);form.resetFields()}setError(undefined);setStorageError(false)}catch{setStorageError(true);setError('本机创建记录暂不可读，请刷新项目列表核对已有项目。')}},[open,storageKey,form]);
 const submit=async(body:StartBody)=>{if(inflight.current)return;inflight.current=true;setBusy(true);setError(undefined);try{if(!pending.current){const value={key:crypto.randomUUID(),body};localStorage.setItem(storageKey,JSON.stringify(value));pending.current=value}const project=await post<Project>('/studio/project-starts',pending.current.body,{'Idempotency-Key':pending.current.key});localStorage.removeItem(storageKey);pending.current=null;setRecovering(false);onCreated(project)}catch(cause){if(cause instanceof ApiError&&cause.status===422){localStorage.removeItem(storageKey);pending.current=null;setRecovering(false)}else setRecovering(Boolean(pending.current));setError(errorText(cause)+'。'+(pending.current?'再次继续会核对同一创建请求，不会重复建立项目。':'请检查填写内容。'))}finally{inflight.current=false;setBusy(false)}};
 return <Modal title="新建商品项目" centered open={open} onCancel={()=>!busy&&onCancel()} footer={null} width={560} className="studio-start-dialog" destroyOnHidden>
  <div className="quick-start-heading"><span className="quick-start-icon"><LayersIcon/></span><span className="studio-kicker">开始一个新项目</span><h2>先告诉我们，是什么商品。</h2><p>输入名称、选择用途，其余设置已为你准备好。</p></div>
  {error&&<Alert role="alert" type="error" showIcon message={error}/>}
  {recovering&&<p className="quick-recovery">已有创建请求等待确认。将沿用上次填写的信息继续。</p>}
  <Form form={form} layout="vertical" initialValues={{target:'amazon_us',template:'sop10'}} onFinish={submit} disabled={busy||recovering}>
   <Form.Item label="商品名称" name="name" rules={[{required:true,whitespace:true,message:'给你的商品起个名称',max:240}]}><Input size="large" autoFocus placeholder="例如：V3 安卓电视机顶盒" autoComplete="off"/></Form.Item>
   <Form.Item label="准备发布到哪里？" name="target"><Radio.Group className="start-targets" options={[{value:'amazon_us',label:'Amazon 美国站'},{value:'temu_us',label:'Temu 美国站'},{value:'ozon_ru',label:'Ozon 俄罗斯站'}]} optionType="button" buttonStyle="solid"/></Form.Item>
   <Form.Item label="这次制作什么？" name="template"><Radio.Group className="start-templates"><Radio value="sop10"><strong>商品套图</strong><span>10 张 · 主图、卖点、场景与规格</span></Radio><Radio value="detail6"><strong>详情页图片</strong><span>6 张 · 商品展示与详情内容</span></Radio></Radio.Group></Form.Item>
   <div className="quick-start-note">将自动建立商品与项目，使用 1600 × 1600 JPEG 起始规格。创建后再上传原图，不会自动生成图片。</div>
  </Form><Button size="large" type="primary" block disabled={storageError} loading={busy} onClick={()=>{if(recovering&&pending.current)void submit(pending.current.body);else form.submit()}}>{recovering?'核对并继续创建':'创建项目，添加商品图'}<ArrowRightIcon/></Button>
 </Modal>;
}
