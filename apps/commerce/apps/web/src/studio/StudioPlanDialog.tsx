import {useEffect,useState} from 'react';
import {Button,Collapse,Form,Input,Modal,Select,Tag} from 'antd';
import type {FormInstance} from 'antd';
import type {Project,Slot} from './types';

const faces=[['FRONT','正面'],['BACK','背面'],['LEFT','左面'],['RIGHT','右面'],['TOP','顶面'],['BOTTOM','底面']].map(([value,label])=>({value,label}));
export function StudioPlanDialog({project,slot,form,busy,onCancel,onSubmit}:{project?:Project;slot?:Slot;form:FormInstance;busy:boolean;onCancel:()=>void;onSubmit:(values:Record<string,unknown>)=>void}){
 const [advanced,setAdvanced]=useState<string[]>([]);
 useEffect(()=>{setAdvanced([])},[slot?.id]);
 return <Modal forceRender title={slot?'策划图'+slot.display_number:'逐图策划'} open={!!slot} footer={null} onCancel={()=>!busy&&onCancel()} className="studio-plan-dialog" width={640}>
  <p className="plan-dialog-intro">资料已经带入，先说清楚这张图想展示什么。</p>
  <Form form={form} name="studio_plan" layout="vertical" onFinish={onSubmit} onFinishFailed={()=>setAdvanced(['evidence'])}>
   <Form.Item label="画面目标" name="goal" rules={[{required:true,whitespace:true,message:'请描述这张图要展示的内容'}]}><Input.TextArea aria-label="本图目标" rows={3} placeholder="例如：用白底展示商品，突出真实外观与材质"/></Form.Item>
   <div className="plan-simple-grid"><Form.Item label="图片用途" name="image_use" rules={[{required:true}]}><Select virtual={false} aria-label="本图用途" options={[{value:'MAIN',label:'主图'},{value:'GALLERY',label:'附图'},{value:'DETAIL',label:'详情图'}]}/></Form.Item><Form.Item label="制作方式" name="route"><Select virtual={false} aria-label="制作方式" options={[{value:'manual_import',label:'人工制作后导入'},{value:'comfyui',label:'ComfyUI（冻结后另行确认执行）'},{value:'offline_fixture',label:'离线测试样例'}]}/></Form.Item></div>
   <Form.Item label="画面上的文字（选填）" name="copy"><Input.TextArea aria-label="实际画面文案" rows={2} placeholder="没有文字可以留空"/></Form.Item>
   <div className="plan-basis-note"><Tag bordered={false}>已带入现有资料</Tag><span>仅使用已确认的商品事实和有参考的视角，可在下方调整。</span></div>
   <Collapse activeKey={advanced} onChange={keys=>setAdvanced(Array.isArray(keys)?keys:[keys])} ghost items={[{key:'evidence',label:'证据与高级设置',forceRender:true,children:<>
    <Form.Item label="采用的事实版本" name="fact_version_ids" rules={[{required:true}]}><Select virtual={false} aria-label="采用的事实版本" mode="multiple" options={project?.facts.filter(f=>f.status==='confirmed').map(f=>({value:f.id,label:f.label+' v'+f.revision}))}/></Form.Item>
    <Form.Item label="采用的参考素材" name="reference_ids" rules={[{required:true}]}><Select virtual={false} aria-label="采用的参考素材" mode="multiple" options={project?.references.map(r=>({value:r.id,label:r.physical_face+' · '+(r.note||r.sha256.slice(0,8))}))}/></Form.Item>
    <Form.Item label="允许展示的物理面" name="allowed_faces" rules={[{required:true,message:'请在有证据的视角中选择'}]}><Select virtual={false} aria-label="允许展示的物理面" mode="multiple" options={faces}/></Form.Item>
   </>}]} />
   <div className="plan-save-footer"><span>保存策划后，再单独确认制作。</span><Button aria-label="冻结本图计划" htmlType="submit" type="primary" loading={busy}>保存本图策划</Button></div>
  </Form>
 </Modal>;
}
