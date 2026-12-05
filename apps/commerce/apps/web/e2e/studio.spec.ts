import {test,expect} from '@playwright/test';
import {readFileSync,mkdirSync,copyFileSync,writeFileSync} from 'node:fs';
import {execFileSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import {fileURLToPath} from 'node:url';
import path from 'node:path';

const commerce=fileURLToPath(new URL('../../../',import.meta.url));
const python=path.join(commerce,process.platform==='win32'?'.venv/Scripts/python.exe':'.venv/bin/python');
const fixture=path.join(commerce,'tests/fixtures/studio/synthetic-sku-a.png');
const evidence=path.resolve(commerce,'docs/evidence');

// M3 evidence capture is opt-in: scripts/ci_native.py exports these public run
// metadata only for the isolated CI run. Ordinary local e2e stays silent.
const m3Enabled=process.env.STUDIO_M3_EVIDENCE==='1';
const m3Dir=process.env.STUDIO_M3_EVIDENCE_DIR||'';
const m3RunId=process.env.STUDIO_M3_RUN_ID||'';
const m3Commit=process.env.STUDIO_M3_COMMIT_SHA||'';
const m3Fixture=process.env.STUDIO_M3_FIXTURE_MANIFEST_HASH||'';
const sha256=(file:string)=>createHash('sha256').update(readFileSync(file)).digest('hex');

test('套图业务闭环：真实服务、人工导入、逐项审核、8/10部分交付',async({page})=>{
 test.setTimeout(240000);
 page.setDefaultTimeout(12000);
 mkdirSync(evidence,{recursive:true});
 // Real UTC start of THIS browser test, plus a stage collector fed only by
 // real responses / DOM observations / assertion results after each assertion.
 const browserStartedAt=new Date().toISOString();
 const stages:Array<{name:string;observed:Record<string,unknown>;assertion:{checked:boolean;passed:boolean}}>=[];
 const stage=(name:string,observed:Record<string,unknown>,passed:boolean)=>{
  stages.push({name,observed,assertion:{checked:true,passed}});
 };
 const provision=JSON.parse(execFileSync(python,['scripts/create_e2e_account.py'],{cwd:commerce,encoding:'utf8'}));
 const account=JSON.parse(readFileSync(provision.account_file,'utf8'));
 const errors:string[]=[];page.on('pageerror',error=>errors.push(error.message));
 // R2-01: the option mouse click was proven flaky (5a PR native142722166129:
// an ant-form-item-label intercepted pointer events at studio.spec.ts choose
// '目标平台'/'amazon'; native142722131290 passed on the same source tree).
// rc-select 1.12.0 OptionList handles ArrowDown/Enter/Escape on the combobox,
// so select the uniquely matched option by bounded keyboard navigation instead.
const choose=async(name:string,text:string)=>{
 const combo=page.getByRole('combobox',{name,exact:true});
 await combo.click();
 const id=await combo.getAttribute('aria-controls');
 const list=page.locator('[id="'+id+'"]');
 const option=list.getByRole('option',{name:text,exact:true});
 await expect(option).toHaveCount(1);
 await expect(option).not.toHaveAttribute('aria-disabled','true');
 const targetId=await option.getAttribute('id');
 expect(targetId).toBeTruthy();
 const optionCount=await list.getByRole('option').count();
 let activeId=await combo.getAttribute('aria-activedescendant');
 for(let step=0;step<optionCount&&activeId!==targetId;step++){
  const previous=activeId;
  await combo.press('ArrowDown');
  // Wait for the async active-id to actually change before reading it back.
  await expect.poll(()=>combo.getAttribute('aria-activedescendant')).not.toBe(previous);
  activeId=await combo.getAttribute('aria-activedescendant');
 }
 await expect(combo).toHaveAttribute('aria-activedescendant',String(targetId));
 await combo.press('Enter');
 if(await combo.getAttribute('aria-expanded')==='true')await combo.press('Escape');
 await combo.blur();
 await expect(combo).toHaveAttribute('aria-expanded','false');
};
 await page.goto('/#suites');
 await page.getByLabel('邮箱',{exact:true}).fill(account.email);
 await page.getByLabel('密码',{exact:true}).fill(account.password);
 await page.getByRole('button',{name:'进入工作台'}).click();
 await expect(page.getByRole('heading',{name:'项目工作台',exact:true})).toBeVisible();
 await page.getByText('高级管理',{exact:true}).click();
 await page.getByRole('button',{name:'新建商品',exact:true}).click();
 let dialog=page.getByRole('dialog',{name:'新建商品',exact:true});
 await dialog.getByLabel('商品名称').fill('SYNTHETIC 浏览器闭环商品');
 await dialog.getByLabel('商品类目').fill('generic');
 await dialog.getByRole('button',{name:'保存商品',exact:true}).click();
 await expect(dialog).not.toBeVisible();
 await page.getByRole('button',{name:'新建SKU',exact:true}).click();
 await choose('所属商品','SYNTHETIC 浏览器闭环商品');
 dialog=page.getByRole('dialog',{name:'建立独立SKU'});
 await dialog.getByLabel('SKU编号').fill('SYN-A');await dialog.getByLabel('SKU名称').fill('合成红色样例');
 await dialog.getByRole('button',{name:'保存SKU并建项目'}).click();
 dialog=page.getByRole('dialog',{name:'新建制作项目',exact:true});
 await expect(dialog).toBeVisible();await dialog.getByLabel('项目名称').fill('合成样例 · DE 十图验收');
 await choose('目标平台','amazon');
 await dialog.getByLabel('目标市场').fill('DE');await dialog.getByLabel('内容语言').fill('de');
 await dialog.getByLabel('目标类目').fill('generic');
 await dialog.getByLabel('宽度像素').fill('1600');await dialog.getByLabel('高度像素').fill('1600');
 await dialog.getByRole('button',{name:'创建项目',exact:true}).click();await expect(dialog).not.toBeVisible();
 await page.getByLabel('参考图片',{exact:true}).setInputFiles(fixture);
 await choose('可见物理面','正面');await page.getByLabel('已核对当前SKU归属、素材职责和可见面').check();
 await page.getByRole('button',{name:'归档参考素材',exact:true}).click();
 await expect(page.getByAltText('参考 FRONT')).toBeVisible();
 await page.getByLabel('事实内容',{exact:true}).fill('合成红色几何产品，正面可见；仅用于系统验收。');
 await choose('确认状态','已依据证据确认');
 await page.getByRole('combobox',{name:'事实来源',exact:true}).click();
 await page.getByRole('option',{name:/商品结构 · FRONT/}).click();await page.locator('input:focus').blur();
 const factSaved=page.waitForResponse(r=>r.url().includes('/studio/skus/')&&r.url().endsWith('/facts')&&r.request().method()==='POST');
 await page.getByRole('button',{name:'保存事实版本',exact:true}).click();
 const factResponse=await factSaved;expect(factResponse.status(),JSON.stringify({response:await factResponse.json(),input:factResponse.request().postDataJSON()})).toBe(201);
 await expect(page.getByText('事实已保存；0个图号需复核',{exact:true})).toBeVisible();
 stage('fact_saved',{status_code:factResponse.status()},factResponse.status()===201);
 await page.getByRole('tab',{name:'2 套图策划'}).click();
 await expect(page.getByRole('button',{name:'策划图9',exact:true})).toBeDisabled();
 await expect(page.getByRole('button',{name:'策划图10',exact:true})).toBeDisabled();
 await page.screenshot({path:path.join(evidence,'browser-studio-plan-desktop.png'),fullPage:true});
 for(let number=1;number<=8;number++){
  await page.getByRole('tab',{name:'2 套图策划'}).click();
  if(number===1){
  await page.getByRole('button',{name:'策划图'+number,exact:true}).click();
  await page.getByText('证据与高级设置',{exact:true}).click();
  await expect(page.getByRole('combobox',{name:'允许展示的物理面',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'冻结本图计划',exact:true}).click();
  await expect(page.getByRole('dialog',{name:'策划图'+number,exact:true})).not.toBeVisible();
  }else if(number===2){
   await page.getByRole('button',{name:'使用建议策划（7张）',exact:true}).click();
   await expect(page.getByText('已为7张图片保存建议策划，可逐张修改',{exact:true})).toBeVisible();
  }
  await page.getByRole('tab',{name:'3 制作与审核'}).click();
  await page.getByRole('button',{name:'导入图'+number,exact:true}).click();
  await page.getByLabel('制作文件',{exact:true}).setInputFiles(fixture);
  await page.getByRole('button',{name:'归档制作文件',exact:true}).click();
  await expect(page.getByRole('dialog',{name:'导入图'+number+'制作文件'})).not.toBeVisible();
  await page.getByRole('button',{name:'审核图'+number,exact:true}).click();
  for(const name of ['商品身份','轮廓接口与材质','包装与配件','文案与证据','场景与尺度','尺寸格式与边缘'])await choose(name,'对照通过');
  await choose('审核结论','通过');
  await page.getByLabel('对照依据与修改意见').fill('已与固定版本的合成参考逐项对照；仅验证操作流程，不作为真实商品质量结论。');
  await page.getByRole('button',{name:'保存本版本审核'}).click();
  await expect(page.getByRole('dialog',{name:'逐项对照审核'})).not.toBeVisible();
 }
 await page.getByRole('tab',{name:'4 文件交付'}).click();
 await page.getByRole('button',{name:'选择已通过的当前图片'}).click();
 await page.getByRole('button',{name:'创建正式交付',exact:true}).click();
 await expect(page.getByText('正式交付 · 8/10张',{exact:true})).toBeVisible();
 await expect(page.getByText('部分范围',{exact:true})).toBeVisible();
 const partialVisible=await page.getByText('正式交付 · 8/10张',{exact:true}).isVisible();
 stage('partial_8_of_10',{label_visible:partialVisible},partialVisible);
 const downloadEvent=page.waitForEvent('download');
 await page.getByRole('link',{name:'下载独立图片和清单'}).click();
 const download=await downloadEvent;const zip=path.join(evidence,'synthetic-studio-partial.zip');await download.saveAs(zip);
 const verification=execFileSync(python,['-c',
  "import sys,json,hashlib; from zipfile import ZipFile; from io import BytesIO; from PIL import Image; z=ZipFile(sys.argv[1]); m=json.loads(z.read('manifest.json')); assert m['delivered_count']==8 and m['total_slots']==10 and m['scope']=='partial'; assert len(m['pending_slots'])==2; assert all(hashlib.sha256(z.read(f['filename'])).hexdigest()==f['sha256'] for f in m['files']); assert all(Image.open(BytesIO(z.read(f['filename']))).size==(1600,1600) for f in m['files']); assert all(not f['real_model_execution'] for f in m['files']); print('8 exact reviewed files; 2 pending; no real-model claim')",zip],{encoding:'utf8'});
 expect(verification).toContain('8 exact reviewed files');
 stage('partial_zip_verification',{stdout:verification.trim()},verification.includes('8 exact reviewed files'));
 await page.screenshot({path:path.join(evidence,'browser-studio-partial-delivery.png'),fullPage:true});
 await page.getByRole('button',{name:'保存方案案例',exact:true}).click();
 const partialCaseDialog=page.getByRole('dialog',{name:'保存方案案例',exact:true});
 await partialCaseDialog.getByLabel('经验、失败原因与修改结果').fill('Synthetic partial delivery: eight reviewed images; two slots still need evidence.');
 await partialCaseDialog.getByRole('button',{name:'确认保存案例',exact:true}).click();
 await expect(partialCaseDialog).not.toBeVisible();
 await expect(page.getByText('案例及来源记录已保存',{exact:true})).toBeVisible();
 await page.reload();await expect(page.getByRole('heading',{name:'项目工作台',exact:true})).toBeVisible();
 await page.getByRole('button',{name:'打开导出交付文件',exact:true}).click();await expect(page.getByText('正式交付 · 8/10张',{exact:true})).toBeVisible();
 const reloadHeadingVisible=await page.getByRole('heading',{name:'项目工作台',exact:true}).isVisible();
 const reloadPartialVisible=await page.getByText('正式交付 · 8/10张',{exact:true}).isVisible();
 stage('reload_recovery',{heading_visible:reloadHeadingVisible,partial_delivery_persisted:reloadPartialVisible},reloadHeadingVisible&&reloadPartialVisible);
 // 同一合成项目补齐 09/10 证据：当前 SKU 的包装视觉参考 + dimensions/package_list 事实。
 await page.getByRole('tab',{name:'1 商品资料'}).click();
 await page.getByLabel('参考图片',{exact:true}).setInputFiles(fixture);
 await choose('素材职责','包装');
 await choose('可见物理面','正面');
 await page.getByLabel('已核对当前SKU归属、素材职责和可见面').check();
 const refSaved=page.waitForResponse(r=>r.url().includes('/studio/skus/')&&r.url().endsWith('/references')&&r.request().method()==='POST');
 await page.getByRole('button',{name:'归档参考素材',exact:true}).click();
 const refResponse=await refSaved;expect(refResponse.status()).toBe(201);
 stage('packaging_reference_saved',{status_code:refResponse.status()},refResponse.status()===201);
 await expect(page.getByAltText('参考 FRONT')).toHaveCount(2);
 const addFact=async(factProject:string,value:string)=>{
  await choose('事实项目',factProject);
  await page.getByLabel('事实内容',{exact:true}).fill(value);
  await choose('确认状态','已依据证据确认');
  await page.getByRole('combobox',{name:'事实来源',exact:true}).click();
  await page.getByRole('option',{name:/包装 ·/}).click();
  await page.locator('input:focus').blur();
  const saved=page.waitForResponse(r=>r.url().includes('/studio/skus/')&&r.url().endsWith('/facts')&&r.request().method()==='POST');
  await page.getByRole('button',{name:'保存事实版本',exact:true}).click();
  const response=await saved;const body=await response.json();
  expect(response.status(),JSON.stringify({response:body})).toBe(201);
  // 新事实不得使已有 8 张计划失效：impacted_slots 必须为空。
  expect(body['impacted_slots']).toEqual([]);
  stage('fact_added:'+factProject,{status_code:response.status(),impacted_slots:body['impacted_slots']},
   response.status()===201&&Array.isArray(body['impacted_slots'])&&body['impacted_slots'].length===0);
 };
 await addFact('尺寸','Synthetic 100 mm，仅用于系统验收');
 await addFact('包装配件清单','Synthetic product only，仅用于系统验收');
 await page.getByRole('tab',{name:'2 套图策划'}).click();
 await expect(page.getByRole('button',{name:'策划图9',exact:true})).toBeEnabled();
 await expect(page.getByRole('button',{name:'策划图10',exact:true})).toBeEnabled();
 expect(await page.getByText('依据已变 需复核').count()).toBe(0);
 for(const number of [9,10]){
  await page.getByRole('tab',{name:'2 套图策划'}).click();
  await page.getByRole('button',{name:'策划图'+number,exact:true}).click();
  await page.getByText('证据与高级设置',{exact:true}).click();
  await expect(page.getByRole('combobox',{name:'允许展示的物理面',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'冻结本图计划',exact:true}).click();
  await expect(page.getByRole('dialog',{name:'策划图'+number,exact:true})).not.toBeVisible();
  await page.getByRole('tab',{name:'3 制作与审核'}).click();
  await page.getByRole('button',{name:'导入图'+number,exact:true}).click();
  await page.getByLabel('制作文件',{exact:true}).setInputFiles(fixture);
  await page.getByRole('button',{name:'归档制作文件',exact:true}).click();
  await expect(page.getByRole('dialog',{name:'导入图'+number+'制作文件'})).not.toBeVisible();
  await page.getByRole('button',{name:'审核图'+number,exact:true}).click();
  for(const name of ['商品身份','轮廓接口与材质','包装与配件','文案与证据','场景与尺度','尺寸格式与边缘'])await choose(name,'对照通过');
  await choose('审核结论','通过');
  await page.getByLabel('对照依据与修改意见').fill('已与固定版本的合成参考逐项对照；仅验证操作流程，不作为真实商品质量结论。');
  await page.getByRole('button',{name:'保存本版本审核'}).click();
  await expect(page.getByRole('dialog',{name:'逐项对照审核'})).not.toBeVisible();
 }
 await page.getByRole('tab',{name:'4 文件交付'}).click();
 await page.getByRole('button',{name:'选择已通过的当前图片'}).click();
 await page.getByRole('button',{name:'创建正式交付',exact:true}).click();
 await expect(page.getByText('正式交付 · 10/10张',{exact:true})).toBeVisible();
 await expect(page.getByText('完整范围',{exact:true})).toBeVisible();
 const completeVisible=await page.getByText('正式交付 · 10/10张',{exact:true}).isVisible();
 stage('complete_10_of_10',{label_visible:completeVisible},completeVisible);
 const completeCard=page.locator('.suite-delivery').filter({hasText:'正式交付 · 10/10张'});
 const completeEvent=page.waitForEvent('download');
 await completeCard.getByRole('link',{name:'下载独立图片和清单'}).click();
 const completeDownload=await completeEvent;const completeZip=path.join(evidence,'synthetic-studio-complete.zip');await completeDownload.saveAs(completeZip);
 const verify10=execFileSync(python,['-c',[
  "import sys,json,hashlib",
  "from zipfile import ZipFile",
  "from io import BytesIO",
  "from PIL import Image",
  "partial=ZipFile(sys.argv[1]);complete=ZipFile(sys.argv[2])",
  "pm=json.loads(partial.read('manifest.json'));cm=json.loads(complete.read('manifest.json'))",
  "assert pm['delivered_count']==8 and pm['total_slots']==10 and pm['scope']=='partial' and len(pm['pending_slots'])==2",
  "assert cm['delivered_count']==10 and cm['total_slots']==10 and cm['scope']=='complete' and cm['pending_slots']==[]",
  "assert cm['mode']=='formal' and cm['created_at'] and cm['sku_code'] and len(cm['files'])==10",
  "partial_human=next(n for n in partial.namelist() if n.endswith('.txt'))",
  "human_name=next(n for n in complete.namelist() if n.endswith('.txt'))",
  "assert set(partial.namelist())==set(f['filename'] for f in pm['files'])|{'manifest.json',partial_human}",
  "assert set(complete.namelist())==set(f['filename'] for f in cm['files'])|{'manifest.json',human_name}",
  "keys={'output_id','slot_id','slot_number','filename','sha256','asset_version_id','review_id','plan_id','plan_revision','plan_sha256','image_use','width','height','mime','byte_size','source_files','route','real_model_execution'}",
  "assert all(set(f)==keys for f in cm['files'])",
  "assert all(pm['files'][i][k]==cm['files'][i][k] for i in range(8) for k in keys)",
  "assert all(partial.read(pm['files'][i]['filename'])==complete.read(cm['files'][i]['filename']) for i in range(8))",
  "assert all(hashlib.sha256(complete.read(f['filename'])).hexdigest()==f['sha256'] for f in cm['files'])",
  "assert all(Image.open(BytesIO(complete.read(f['filename']))).size==(1600,1600) for f in cm['files'])",
  "assert all(f['width']==1600 and f['height']==1600 and f['byte_size']>0 and f['mime'] in ('image/jpeg','image/png') for f in cm['files'])",
  "assert all(f['review_id'] and f['image_use']==('MAIN' if f['slot_number']==1 else 'GALLERY') and f['plan_revision']>=1 and len(f['plan_sha256'])==64 and f['source_files']==[] and not f['real_model_execution'] for f in cm['files'])",
  "h=complete.read(human_name).decode('utf-8')",
  "assert cm['sku_code'] in h and cm['marketplace'] in h and cm['language'] in h and cm['image_use'] in h and cm['created_at'] in h and cm['scope'] in h",
  "assert all(f['filename'] in h and f['sha256'] in h and f['output_id'] in h and f['asset_version_id'] in h and f['review_id'] in h and f['plan_id'] in h and f['plan_sha256'] in h and ('revision='+str(f['plan_revision'])) in h and (str(f['width'])+'x'+str(f['height'])) in h and str(f['byte_size']) in h for f in cm['files'])",
  "assert not any(s in h for s in ('object_key','bucket','storage_version_id','request_hash','idempotency_key','password','secret','token'))",
  "print('10/10 complete; first eight unchanged; no pending; human/JSON consistent; no extra files')"
 ].join('\n'),zip,completeZip],{encoding:'utf8'});
 expect(verify10).toContain('10/10 complete');
 stage('complete_zip_verification',{stdout:verify10.trim()},verify10.includes('10/10 complete'));
 await page.screenshot({path:path.join(evidence,'browser-studio-complete-delivery.png'),fullPage:true});
 await page.setViewportSize({width:390,height:844});
 await page.screenshot({path:path.join(evidence,'browser-studio-mobile.png'),fullPage:true});
 const mobileNoOverflow=await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth);
 expect(mobileNoOverflow).toBeTruthy();
 expect(errors).toEqual([]);
 stage('viewport_390px',{width:390,height:844,no_horizontal_overflow:mobileNoOverflow},mobileNoOverflow);
 stage('no_page_errors',{page_errors:errors.length},errors.length===0);
 // ---- M3 observations: written ONLY after the whole flow and 10/10 passed ----
 if(m3Enabled&&m3Dir){
  mkdirSync(m3Dir,{recursive:true});
  const sampleDir=path.join(m3Dir,'m3-delivery-sample');mkdirSync(sampleDir,{recursive:true});
  const sampleNames=['synthetic-studio-partial.zip','synthetic-studio-complete.zip'];
  const samples=sampleNames.map(name=>{
   const source=path.join(evidence,name);
   const target=path.join(sampleDir,name);
   copyFileSync(source,target); // original bytes of THIS run's two verified packages
   const sourceHash=sha256(source);const targetHash=sha256(target);
   expect(targetHash).toBe(sourceHash); // real byte-level equality, no fake hash
   return {name,path:'work/ci-public/m3-evidence/m3-delivery-sample/'+name,
    sha256:sourceHash,bytes:readFileSync(target).length,
    bytes_match_browser_observation:targetHash===sourceHash};
  });
  const screenshotNames=['browser-studio-plan-desktop.png','browser-studio-partial-delivery.png',
   'browser-studio-complete-delivery.png','browser-studio-mobile.png'];
  const screenshots=screenshotNames.map(name=>{
   const file=path.join(evidence,name);
   return {name,path:'apps/commerce/docs/evidence/'+name,
    sha256:sha256(file),bytes:readFileSync(file).length};
  });
  const assertions=[
   {name:'partial_8_of_10_visible',actual:partialVisible,expected:true},
   {name:'reload_recovered',actual:reloadHeadingVisible,expected:true},
   {name:'partial_state_persisted_after_reload',actual:reloadPartialVisible,expected:true},
   {name:'ten_of_ten_visible',actual:completeVisible,expected:true},
   {name:'mobile_width_390_no_overflow',actual:mobileNoOverflow,expected:true},
   {name:'page_errors_empty',actual:errors.length,expected:0},
   {name:'partial_zip_verified',actual:verification.includes('8 exact reviewed files'),expected:true},
   {name:'complete_zip_verified',actual:verify10.includes('10/10 complete'),expected:true},
   {name:'first_eight_unchanged',actual:verify10.includes('10/10 complete'),expected:true},
  ];
  const observations={
   run_id:m3RunId,commit_sha:m3Commit,fixture_manifest_hash:m3Fixture,
   started_at:browserStartedAt,environment_id:'production-browser',verification_level:'L4',
   stages,assertions,
   flow:{partial_delivery:'8/10',complete_delivery:'10/10',
    partial_delivery_visible:partialVisible,complete_delivery_visible:completeVisible},
   reload:{after_reload_heading_visible:reloadHeadingVisible,
    partial_state_persisted:reloadPartialVisible},
   viewport:{width:390,height:844,no_horizontal_overflow:mobileNoOverflow},
   screenshots,samples,
   limitations:[
    'Synthetic studio fixture; manual_import/offline sample routes, real_model_execution=false.',
    'Not a real model execution and not a real product quality sign-off; no real V3 assets.',
    'Only this run\'s two verified packages are copied into the owned CI-public '
    +'subdirectory; no broad *.zip upload, no historical package or private config.',
    'Screenshots are referenced and hashed by a current index, never duplicated or '
    +'taken from historical root docs/execution/evidence/browser.',
    'M0-M2 evidence gaps, A05 coverage and M4/M5 real quality remain out of scope.',
    'BIZ_CLOSED stays PENDING_ROOT_ACCEPTANCE; no EXECUTION_CLOSED/PROJECT_ACCEPTED.',
   ],
  };
  writeFileSync(path.join(m3Dir,'_browser-observations.json'),
   JSON.stringify(observations,null,2)+'\n');
 }
 // Reuse the already completed synthetic business flow for the M5 case UI.
 // These are real application APIs; manually entered metrics are synthetic,
 // never real marketplace performance or a real V3 quality sign-off.
 await page.setViewportSize({width:1440,height:1000});
 const savedCaseResponse=page.waitForResponse(response=>response.url().endsWith('/cases')&&response.request().method()==='POST'&&response.status()===201);
 await page.getByRole('button',{name:'保存方案案例',exact:true}).first().click();
 const saveCaseDialog=page.getByRole('dialog',{name:'保存方案案例',exact:true});
 await saveCaseDialog.getByLabel('经验、失败原因与修改结果').fill('Synthetic fixture: confirmed source, corrected pending evidence, no real marketing result.');
 await saveCaseDialog.getByRole('button',{name:'确认保存案例',exact:true}).click();
 const savedCase=await (await savedCaseResponse).json();
 await page.getByRole('tab',{name:'5 案例与反馈'}).click();
 const search=page.getByLabel('检索方案案例');await search.fill('合成样例');await search.press('Enter');
 await page.getByRole('button',{name:'查看与复用',exact:true}).first().click();
 const caseDialog=page.getByRole('dialog',{name:'案例结构与来源记录'});
 await expect(caseDialog.getByText('暂无营销效果数据',{exact:true})).toBeVisible();
 await caseDialog.getByLabel('来源或报告编号').fill('Synthetic browser entry; no real marketing evidence');
 await caseDialog.getByLabel('统计开始日期').fill('2026-11-01');
 await caseDialog.getByLabel('统计结束日期').fill('2026-11-30');
 await caseDialog.getByLabel('曝光',{exact:true}).fill('100');
 await caseDialog.getByLabel('点击',{exact:true}).fill('5');
 await caseDialog.getByRole('button',{name:'保存人工反馈',exact:true}).click();
 await expect(caseDialog.getByText('曝光：100；点击：5；订单：未提供',{exact:true})).toBeVisible();
 const targetSku=caseDialog.getByLabel('案例复用目标SKU');
 await targetSku.press('ArrowDown');await targetSku.press('Enter');
 if(await targetSku.getAttribute('aria-expanded')==='true')await targetSku.press('Escape');
 await caseDialog.getByLabel('案例新项目标题').fill('Synthetic case structure reuse');
 const reusedResponse=page.waitForResponse(response=>response.url().endsWith('/reuse')&&response.request().method()==='POST'&&response.status()===201);
 await caseDialog.getByRole('button',{name:'仅复用结构创建项目',exact:true}).click();
 const reused=await (await reusedResponse).json();
 expect(reused.source_case_id).toBe(savedCase.id);expect(reused.outputs).toEqual([]);expect(reused.deliveries).toEqual([]);
 expect(reused.slots).toHaveLength(10);expect(reused.slots.every((slot:{plan_id:string|null})=>slot.plan_id===null)).toBe(true);
 await expect(caseDialog).not.toBeVisible();
 await page.getByText('项目规格与执行说明',{exact:true}).click();
 await expect(page.getByText(/已验收 0\/10 张/)).toBeVisible();
 expect(errors).toEqual([]);
 await page.screenshot({path:path.join(evidence,'browser-studio-case-reuse.png'),fullPage:true});
 writeFileSync(path.join(evidence,'studio-case-browser.json'),JSON.stringify({
  scope:'native-app-and-browser-with-synthetic-product-and-manually-entered-synthetic-marketing-counts',
  commit_sha:process.env.GITHUB_SHA||null,case_id:savedCase.id,reused_project_id:reused.id,
  observed_reused_slots:reused.slots.length,observed_reused_outputs:reused.outputs.length,
  observed_reused_deliveries:reused.deliveries.length,real_model_execution:false,real_marketing_data:false,
 },null,2)+'\n');
});
