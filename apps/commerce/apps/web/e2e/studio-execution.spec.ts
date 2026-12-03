import {test,expect} from '@playwright/test';
import {createHash} from 'node:crypto';
import {readFileSync,mkdirSync,writeFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import path from 'node:path';

// Browser regression of the production UI with explicitly mocked business
// APIs. This is not a backend, model, host-cancellation or V3 quality proof.
test('模拟执行接口：回复丢失后刷新和重载不自动重发',async({page,context})=>{
 const startedAt=new Date().toISOString();
 const id=(digit:string)=>digit.repeat(8)+'-'+digit.repeat(4)+'-4'+digit.repeat(3)+'-8'+digit.repeat(3)+'-'+digit.repeat(12);
 const owner=id('1'),projectId=id('2'),sku=id('3'),slot=id('4'),reference=id('5'),source=id('6'),product=id('7'),fact=id('8'),plan=id('9');
 const sha='a'.repeat(64),stamp=new Date().toISOString();
 const ref={id:reference,asset_version_id:source,role:'product',physical_face:'FRONT',confirmed:true,note:'Synthetic mocked reference',sha256:sha};
 const project={id:projectId,product_id:product,sku_id:sku,title:'SYNTHETIC 执行界面回归',
  marketplace:'US',platform:'amazon',language:'en',category:'generic',image_use:'GALLERY',revision:3,
  output_spec:{width:256,height:256,format:'png',max_bytes:3000000},
  facts:[{id:fact,fact_key:'appearance',revision:1,label:'合成外观',value:'Synthetic block',status:'confirmed',conditions:'',reference_ids:[reference]}],
  references:[ref],slots:[{id:slot,display_number:1,title:'合成商品正面',purpose:'product',required_fact_keys:['appearance'],
   plan_id:plan,plan_stale:false,current_output_id:null,readiness:{status:'ready',reasons:[]},
   plan:{image_use:'GALLERY',goal:'Synthetic',copy:'Synthetic',allowed_faces:['FRONT'],route:'comfyui',facts:[{id:fact}],references:[ref]}}],
  archived_slots:[],outputs:[],deliveries:[]};
 const records:Array<Record<string,unknown>>=[];
 const notes:Array<Record<string,unknown>>=[];
 let posts=0,notePosts=0,planPosts=0;
 let configurationUnavailable=false;
 const errors:string[]=[];page.on('pageerror',error=>errors.push(error.message));
 const commerce=fileURLToPath(new URL('../../../',import.meta.url));
 const png=readFileSync(path.join(commerce,'tests/fixtures/studio/synthetic-sku-a.png'));
 await context.route('**/api/v1/**',async route=>{
  const request=route.request(),url=new URL(request.url()),pathname=url.pathname.replace('/api/v1','');
  const json=(value:unknown,status=200)=>route.fulfill({status,contentType:'application/json',body:JSON.stringify(value)});
  if(pathname.endsWith('/preview'))return route.fulfill({contentType:'image/png',body:png});
  if(pathname==='/auth/me')return json({id:owner,email:'ui-mock@test.invalid',display_name:'Synthetic UI'});
  if(pathname==='/credits/balance')return json({available:0,reserved:0,funded_total:0,spent_total:0});
  if(pathname==='/products')return json({items:[{id:product,name:'Synthetic',category:'generic',revision:1,archived_at:null}],next_cursor:null});
  if(pathname==='/studio/skus')return json({items:[{id:sku,product_id:product,code:'MOCK',name:'Synthetic'}]});
  if(pathname==='/studio/projects')return json({items:[{...project,sku_code:'MOCK'}]});
  if(pathname==='/studio/projects/'+projectId)return json(project);
  if(pathname==='/studio/projects/'+projectId+'/slots/'+slot+'/plans'&&request.method()==='POST'){
   const body=request.postDataJSON();expect(body.image_use).toBe('MAIN');expect(body.route).toBe('comfyui');
   planPosts++;project.slots[0].plan.image_use=body.image_use;project.revision++;
   return json({id:plan,revision:2},201);
  }
  if(pathname==='/studio/connections/local')return configurationUnavailable?json({error:{code:'request_failed'}},503):json({configured:true,profile_id:'mock-only',profile_sha256:sha,execution_enabled:true});
  if(pathname==='/studio/connections/local/diagnose')return json({configured:true,verdict:{state:'ready',inference_ready:true,generation_template_verified:true}});
  if(pathname==='/studio/projects/'+projectId+'/executions')return json({items:records,next_cursor:null});
  if(pathname.endsWith('/executions')&&request.method()==='POST'){
   posts++;
   const key=request.headers()['idempotency-key'];
   const bytes=createHash('sha1').update(Buffer.from(owner.replaceAll('-',''),'hex')).update('studio-execution:'+key).digest().subarray(0,16);
   bytes[6]=(bytes[6]&15)|80;bytes[8]=(bytes[8]&63)|128;
   const hex=bytes.toString('hex'),intent=[hex.slice(0,8),hex.slice(8,12),hex.slice(12,16),hex.slice(16,20),hex.slice(20)].join('-');
   records.push({id:intent,project_id:projectId,slot_id:slot,plan_id:plan,source_asset_version_id:source,
    profile_id:'mock-only',execution_kind:'image_inference',status:'uncertain',cancel_requested:false,
    created_at:stamp,updated_at:stamp,can_cancel:false,previous_intent_id:null});
   return route.abort('failed'); // server observation exists, HTTP reply lost
  }
  if(pathname.endsWith('/notes')){
   if(request.method()==='POST'){
    notePosts++;const body=request.postDataJSON();
    notes.push({...body,observed_status:'uncertain',created_at:stamp});
    return json({id:body.id,idempotent_replay:false},201);
   }
   return json({items:notes});
  }
  return json({items:[],next_cursor:null});
 });
 await page.goto('/#suites');
 await page.getByRole('button',{name:'打开安排每张图片',exact:true}).click();
 await page.getByRole('button',{name:'策划图1',exact:true}).click();
 const useCombo=page.getByRole('combobox',{name:'本图用途',exact:true});
 await useCombo.click();
 await page.getByRole('option',{name:'主图',exact:true}).click();
 const routeCombo=page.getByRole('combobox',{name:'制作方式',exact:true});
 await routeCombo.click();
 await expect(page.getByRole('option',{name:'ComfyUI（冻结后另行确认执行）',exact:true})).toBeVisible();
 await routeCombo.press('Escape');await routeCombo.blur();
 await page.getByRole('button',{name:'冻结本图计划',exact:true}).click();
 await expect.poll(()=>planPosts).toBe(1);
 expect(posts).toBe(0); // Freezing a ComfyUI plan must never submit generation.
 await page.getByRole('tab',{name:'3 制作与审核'}).click();
 await page.getByRole('button',{name:'检查连接与资源'}).click();
 // Loading icons can change the accessible name; retain the same slot action
 // locator while asserting that its enabled/disabled state really changes.
 const start=page.locator('.execution-slot').first().locator('.execution-slot-heading').getByRole('button');
 await expect(start).toBeEnabled();await start.click();
 await expect(start).toBeDisabled();
 await expect.poll(()=>posts).toBe(1);
 await expect(page.getByText('操作结果尚未确认。请刷新记录核对，避免重复提交。',{exact:true})).toBeVisible();
 await expect(start).toBeDisabled();
 await page.getByRole('button',{name:'刷新执行记录',exact:true}).click();
 await expect(page.getByText('状态待核实',{exact:true})).toBeVisible();
 await page.reload();
 await page.getByRole('button',{name:'打开制作与检查',exact:true}).click();
 await expect(page.getByText('状态待核实',{exact:true})).toBeVisible();
 await expect(page.getByRole('button',{name:'新建制作尝试'})).toBeDisabled();
 expect(posts).toBe(1);
 await page.getByRole('button',{name:'查看或记录处理意见'}).click();
 const execution=page.getByLabel('选择执行记录');
 await execution.press('ArrowDown');await execution.press('Enter');
 if(await execution.getAttribute('aria-expanded')==='true')await execution.press('Escape');
 await page.getByLabel('处理意见',{exact:true}).fill('Synthetic operator note: retain unknown and do not resubmit.');
 await page.getByRole('button',{name:'保存处理意见'}).click();
 await expect.poll(()=>notePosts).toBe(1);
 await expect(page.getByText('Synthetic operator note: retain unknown and do not resubmit.',{exact:true})).toBeVisible();
 expect(records[0].status).toBe('uncertain');expect(posts).toBe(1);expect(errors).toEqual([]);
 const evidence=path.join(commerce,'docs/evidence');mkdirSync(evidence,{recursive:true});
 await page.screenshot({path:path.join(evidence,'browser-studio-execution-unknown-mock.png'),fullPage:true});
 const unknownStatus=records[0].status;
 await expect(page.getByRole('button',{name:'保存处理意见'})).not.toHaveClass(/ant-btn-loading/);
 const closeNotes=page.getByRole('button',{name:'关闭处理记录',exact:true});
 await expect(closeNotes).toBeEnabled();await closeNotes.click();
 await expect(page.getByRole('dialog',{name:'执行处理记录'})).not.toBeVisible();
 configurationUnavailable=true;records[0].status='failed';
 await page.getByRole('button',{name:'刷新执行记录',exact:true}).click();
 await expect(page.getByText('制作失败',{exact:true})).toBeVisible();
 await expect(page.getByRole('button',{name:'新建制作尝试'})).toBeDisabled();
 expect(posts).toBe(1);expect(errors).toEqual([]);
 writeFileSync(path.join(evidence,'studio-execution-ui-mock.json'),JSON.stringify({
  started_at:startedAt,commit_sha:process.env.GITHUB_SHA||null,scope:'production-browser-with-mocked-business-APIs',
  real_host_execution:false,real_product_quality:false,posts_after_reload:posts,operator_notes:notePosts,
  explicit_plan_use:'MAIN',plan_posts:planPosts,generation_posts_during_plan_freeze:0,
  observed_unknown_status:unknownStatus,status_after_config_outage:records[0].status,page_errors:errors,
 },null,2)+'\n');
});
