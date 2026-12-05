import {ArrowRightIcon, CheckIcon, FileTextIcon, ImageIcon, LayersIcon, MixerHorizontalIcon, PlusIcon} from '@radix-ui/react-icons';
import type {Project, Slot} from './types';

type Stage='evidence'|'plan'|'review'|'delivery';
const stages=[{key:'evidence',title:'准备商品资料',detail:'原图、规格与外观',icon:ImageIcon},{key:'plan',title:'安排每张图片',detail:'用途、画面与文案',icon:LayersIcon},{key:'review',title:'制作与检查',detail:'制作成图，逐张确认',icon:MixerHorizontalIcon},{key:'delivery',title:'导出交付文件',detail:'下载已通过的图片',icon:FileTextIcon}] as const;

export function nextProjectAction(project:Project):{stage:Stage;title:string;description:string;slot?:Slot}{
 const ready=project.slots.filter(s=>s.readiness.status==='ready');
 if(!project.references.length||!project.facts.some(f=>f.fact_key==='appearance'&&f.status==='confirmed'))return {stage:'evidence',title:'上传商品图，完善商品资料',description:'先添加真实商品图片，再确认外观。其余规格可以逐步补充。'};
 const unplanned=ready.filter(s=>!s.plan_id||s.plan_stale);
 if(unplanned.length)return {stage:'plan',title:`继续策划 ${unplanned.length} 张图片`,description:'已确认的商品资料会自动带入。你只需说明这张图想展示什么。',slot:unplanned[0]};
 const eligible=project.outputs.filter(o=>o.eligible);
 if(eligible.length)return {stage:'delivery',title:`导出 ${eligible.length} 张已通过的图片`,description:'可以先交付已完成的部分，其余图片稍后继续。'};
 if(ready.some(s=>s.plan_id&&!s.plan_stale))return {stage:'review',title:'继续制作与检查图片',description:'选择本机 AI 制作，或导入已经制作好的图片，再对照商品确认。'};
 return {stage:'evidence',title:'补齐剩余图片需要的资料',description:'按图号查看缺少的尺寸、包装或其他资料，已完成内容会保留。'};
}

export function StudioOverview({project,onGo,onNew}:{project:Project;onGo:(stage:Stage)=>void;onNew:()=>void}){
 const next=nextProjectAction(project);
 const approved=new Set(project.outputs.filter(o=>o.eligible).map(o=>o.slot_id)).size;
 const planned=project.slots.filter(s=>s.plan_id&&!s.plan_stale).length;
 const reference=project.references.find(r=>r.role==='product');
 const ratio=project.slots.length?approved/project.slots.length:0;
 return <div className="studio-overview" aria-label="项目概览">
  <div className="overview-heading"><div><span className="studio-kicker">YOUR PRODUCT WORKSPACE</span><h2>把商品，呈现得更好。</h2><p>一次专注一步。从真实资料开始，到可以交付的图片。</p></div><button className="quiet-action" onClick={onNew}><PlusIcon/>添加新商品</button></div>
  <div className="overview-layout">
   <section className="project-showcase"><div className="showcase-caption"><span className="live-dot"/>当前制作项目<span className="showcase-market">{project.platform.toUpperCase()} · {project.marketplace} / {project.language}</span></div><div className="showcase-art">{reference?<img alt="当前项目商品预览" src={'/api/v1/studio/references/'+reference.id+'/preview'}/>:<div className="showcase-empty"><ImageIcon/><span>你的商品，从这里开始</span><button onClick={()=>onGo('evidence')}>添加第一张商品图<ArrowRightIcon/></button></div>}</div><div className="showcase-footer"><div><h3>{project.title}</h3><span>{project.output_spec.width} × {project.output_spec.height} · {project.output_spec.format.toUpperCase()} · {project.slots.length} 张套图</span></div><span className="project-status">{approved===project.slots.length?'图片已通过':'制作中'}</span></div></section>
   <aside className="next-action-card"><span className="studio-kicker">接下来做什么</span><div className="next-action-number">{String(stages.findIndex(s=>s.key===next.stage)+1).padStart(2,'0')}<span>/ 04</span></div><h3>{next.title}</h3><p>{next.description}</p><button className="studio-primary-action" onClick={()=>onGo(next.stage)}>{next.stage==='evidence'?'准备商品资料':next.stage==='plan'?'继续策划':next.stage==='review'?'进入制作与审核':'查看可交付图片'}<ArrowRightIcon/></button><div className="project-progress"><div><span>当前图片通过进度</span><strong>{approved}<small> / {project.slots.length}</small></strong></div><div className="project-progress-track"><span style={{transform:`scaleX(${ratio})`}}/></div><p>{project.references.length} 份参考资料<span>·</span>{planned} 张已策划</p></div></aside>
  </div>
  <div className="workflow-heading"><h3>一条清晰的制作流程</h3><span>随时继续，资料与历史都会保留</span></div>
  <div className="workflow-stages">{stages.map((stage,index)=>{const Icon=stage.icon;const done=stage.key==='evidence'?project.references.length>0&&project.facts.some(f=>f.fact_key==='appearance'&&f.status==='confirmed'):stage.key==='plan'?planned===project.slots.length:stage.key==='review'?approved===project.slots.length:project.deliveries.some(d=>d.mode==='formal'&&d.status==='ready'&&d.manifest.scope==='complete');return <button key={stage.key} aria-label={'打开'+stage.title} className={'workflow-stage '+(next.stage===stage.key?'is-next':'')} onClick={()=>onGo(stage.key)}><span className="workflow-stage-top"><span className="stage-icon"><Icon/></span><span className="stage-number">{done?<CheckIcon/>:String(index+1).padStart(2,'0')}</span></span><strong>{stage.title}</strong><span>{stage.detail}</span><ArrowRightIcon className="stage-arrow"/></button>})}</div>
 </div>;
}
