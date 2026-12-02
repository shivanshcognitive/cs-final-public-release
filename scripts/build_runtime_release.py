"""Build an independent publishing folder; never initialize Git, install or deploy."""
from pathlib import Path,PureWindowsPath
import argparse,hashlib,json,re,shutil,zipfile,ast,base64
from io import BytesIO
ROOT=Path(__file__).resolve().parents[1]
POLICY='configs/deployment/runtime-release.v1.json'
SECRET_PATTERNS=[('openrouter_key',re.compile(r'sk-or-v1-[A-Za-z0-9_-]{24,}')),('openai_key',re.compile(r'sk-(?!or-v1-)(?:proj-|svcacct-)?[A-Za-z0-9_-]{32,}')),('huggingface_key',re.compile(r'hf_[A-Za-z0-9]{32,}')),('github_token',re.compile(r'(?:ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{35,})')),('google_key',re.compile(r'AIza[A-Za-z0-9_-]{30,}'))]
TEXT_EXTENSIONS={'.py','.md','.txt','.json','.jsonl','.csv','.html','.svg','.toml','.yml','.yaml','.ipynb','.example'}
def safe_path(root,relative):
 if not isinstance(relative,str) or not relative or '\x00' in relative:raise ValueError('Invalid project-relative path')
 normalized=relative.replace('\\','/');raw=PureWindowsPath(relative)
 if Path(normalized).is_absolute() or raw.drive or '..' in raw.parts:raise ValueError('Absolute/traversing paths prohibited')
 base=Path(root).resolve();candidate=base/normalized
 if candidate.is_symlink():raise ValueError('Symlink publication prohibited')
 target=candidate.resolve();target.relative_to(base);return target

def file_sha(path):
 h=hashlib.sha256()
 with Path(path).open('rb') as stream:
  for block in iter(lambda:stream.read(1048576),b''):h.update(block)
 return h.hexdigest()

def collect(root,policy):
 root=Path(root).resolve();selected=set()
 for directory in policy['source_directories']+policy['extra_runtime_directories']:
  for path in safe_path(root,directory).rglob('*'):
   if path.is_symlink():raise ValueError('Symlink encountered')
   if path.is_file() and '__pycache__' not in path.parts and path.suffix not in {'.pyc','.pyo'}:selected.add(path.relative_to(root).as_posix())
 for relative in policy['root_files']+policy['runtime_files']:
  if not safe_path(root,relative).is_file():raise ValueError('Missing selected file: '+relative)
  selected.add(relative.replace('\\','/'))
 for path in (root/'reference-files').glob('*.pdf'):selected.add(path.relative_to(root).as_posix())
 for name in ['dashboard/ui-v1','dashboard/ui-v2','dashboard/ui-v3','dashboard/ui-v4','dashboard/release-batch-1','dashboard/release-batch-2','services/service-v1','scenarios/service-v1','reporting/luna-service-v1','reporting/luna-service-live-v1']:
  folder=root/'artifacts'/name
  if folder.exists():
   for path in folder.rglob('*'):
    if path.is_file() and path.suffix in {'.json','.html','.md','.png','.svg','.pdf','.docx'} and not any(word in path.name for word in ['diagnostic','initial','failure']):selected.add(path.relative_to(root).as_posix())
 for path in (root/'artifacts/deployment/release-v1').glob('*.json'):
  if path.name not in {'verification.json','staged-runtime-probe.json','publication-scan.json','build-summary.json'}:selected.add(path.relative_to(root).as_posix())
 for relative in selected:
  if (Path(relative).name.startswith('.env') and relative!='.env.example') or (Path(relative).name.startswith('secrets') and relative.endswith('.toml')) or any(x in {'.git','.tmp','__pycache__'} or x.startswith('.venv') for x in Path(relative).parts) or 'secrets.toml' in relative or relative.startswith('data/') and relative!='data/demo/dataset-replay.v1.json':raise ValueError('Private or unapproved selected path: '+relative)
  if safe_path(root,relative).stat().st_size>=policy['max_regular_git_file_bytes']:raise ValueError('Regular Git limit exceeded: '+relative)
 return sorted(selected)

def text_for_scan(path):
 if path.suffix.lower() in TEXT_EXTENSIONS or path.name.startswith('.env'):return path.read_text(encoding='utf-8',errors='replace')
 if path.suffix.lower()=='.pdf':
  from pypdf import PdfReader
  return '\n'.join(page.extract_text() or '' for page in PdfReader(path).pages)
 if path.suffix.lower()=='.docx':
  with zipfile.ZipFile(path) as archive:return '\n'.join(archive.read(name).decode('utf-8',errors='replace') for name in archive.namelist() if name.endswith('.xml'))
 return None

def mask_binary_images(text):
 images=[]
 def replace(match):
  try:
   from PIL import Image
   raw=base64.b64decode(match.group(2),validate=False)
   with Image.open(BytesIO(raw)) as image:image.verify()
   images.append({'type':match.group(1),'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()})
   return '[verified binary image omitted from text scan]'+('\n'*match.group().count('\n'))
  except Exception:return match.group()
 return re.sub(r'data:image/(png|jpeg|gif|webp);base64,([A-Za-z0-9+/=\r\n]+)',replace,text),images

def scan_files(root,files):
 findings=[];unscanned=[];seen={};count=0;embedded_images=[]
 for relative in files:
  path=safe_path(root,relative);digest=file_sha(path)
  if digest in seen:findings.extend({**row,'path':relative} for row in seen[digest]);continue
  text=text_for_scan(path)
  if text is None:unscanned.append(relative);continue
  text,images=mask_binary_images(text);embedded_images.extend({**image,'path':relative} for image in images);count+=1;rows=[]
  for category,pattern in SECRET_PATTERNS:
   for match in pattern.finditer(text):rows.append({'path':relative,'category':category,'line':text.count('\n',0,match.start())+1,'matched_value_sha256':hashlib.sha256(match.group().encode()).hexdigest()})
  seen[digest]=rows;findings.extend(rows)
 return {'files_selected':len(files),'unique_text_contents_scanned':count,'credential_pattern_findings':findings,'binary_or_image_only_not_text_scanned':unscanned,'embedded_binary_images_not_OCR_scanned':embedded_images,'scope':'Pattern scan, not complete secret/PII detection. PDF/DOCX text extracted; validated image data URIs treated as binary, no OCR.'}

def requirements(root):
 metadata=json.loads((Path(root)/'artifacts/deployment/release-v1/linux-package-metadata.json').read_text());closure=json.loads((Path(root)/'artifacts/deployment/release-v1/linux-dependency-closure.json').read_text())
 if closure['missing_wheels'] or closure['dependency_problems']:raise ValueError('Linux metadata closure failed')
 rows=['# CPython 3.13 / Linux x86_64. CPU-only torch from official wheel with SHA-256.','# Metadata closure verified; Linux/hosted execution remains a separate gate.']
 for entry in sorted(metadata['packages'],key=lambda x:x['name'].lower()):rows.append('torch @ '+closure['cpu_torch']['url'] if entry['name'].lower()=='torch' else entry['name']+'=='+entry['version'])
 return '\n'.join(rows)+'\n'

def verify_tree(root,full=True):
 root=Path(root).resolve();manifest=json.loads((root/'runtime-manifest.json').read_text(encoding='utf-8'));failures=[]
 launcher=root/'launch_cloud.py'
 if launcher.is_file():
  code=ast.parse(launcher.read_text(encoding='utf-8'));expected=next((node.value.value for node in code.body if isinstance(node,ast.Assign) and any(isinstance(target,ast.Name) and target.id=='EXPECTED_MANIFEST' for target in node.targets)),None)
  if expected!=file_sha(root/'runtime-manifest.json'):raise ValueError('Bootstrap manifest binding differs')
 for relative,row in manifest['files'].items():
  path=safe_path(root,relative)
  if not path.is_file() or path.stat().st_size!=row['bytes'] or full and file_sha(path)!=row['sha256']:failures.append(relative)
 if failures:raise ValueError('Release integrity failure: '+', '.join(failures[:5]))
 return {'files_verified':len(manifest['files']),'full_hash_verification':full,'release_id':manifest['release_id']}

def build(root,output=None):
 root=Path(root).resolve();policy=json.loads((root/POLICY).read_text());target=safe_path(root,policy['output_directory'] if output is None else output);target.relative_to(root/'deployment')
 if target.exists() and any(target.iterdir()):raise ValueError('Publishing directory exists; preserve rather than overwrite')
 files=collect(root,policy);scan=scan_files(root,files);evidence=root/'artifacts/deployment/release-v1';evidence.mkdir(parents=True,exist_ok=True);(evidence/'publication-scan.json').write_text(json.dumps(scan,indent=2),encoding='utf-8')
 if scan['credential_pattern_findings']:raise ValueError('Credential-like values found; inspect masked publication-scan.json before copying')
 target.mkdir(parents=True,exist_ok=True);origins={}
 for relative in files:
  destination=safe_path(target,relative);destination.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(safe_path(root,relative),destination);origins[relative]=relative
 intro='# ChainShield academic release candidate\n\nDeploy **launch_cloud.py**, Python **3.13**. Configure business-account hashes in Streamlit Secrets; no default passwords. Frozen runtime assets are included. See docs/deployment/streamlit-release.md and THIRD_PARTY_NOTICES.md. Hosted acceptance remains pending. The original project README follows in full.\n\n---\n\n'
 (target/'README.md').write_bytes(intro.encode()+(root/'README.md').read_bytes());origins['README.md']='generated introduction + complete original README'
 (target/'requirements.txt').write_text(requirements(root),encoding='utf-8');origins['requirements.txt']='generated Linux metadata closure'
 (target/'.python-version').write_text('3.13\n');origins['.python-version']='generated minor target; select 3.13 in hosting settings'
 (target/'.gitattributes').write_bytes(b'* -text\n');origins['.gitattributes']='byte-preserving checkout required by frozen hashes'
 (target/'.gitignore').write_text('.venv*/\nvenv/\n__pycache__/\n*.py[cod]\n.streamlit/secrets*\n.env\n.env.*\n!.env.example\n.tmp/\n*.chainshield.json\n',encoding='utf-8');origins['.gitignore']='private-file exclusions, runtime artifacts intentionally included'
 with (target/'.gitignore').open('a',encoding='utf-8') as stream:
  for relative in files:
   if relative.endswith('.chainshield.json'):stream.write('!/'+relative+'\n')
 folder=target/'.streamlit';folder.mkdir(exist_ok=True);(folder/'config.toml').write_text((root/'.streamlit/config.toml').read_text().replace('address = "127.0.0.1"','address = "0.0.0.0"'),encoding='utf-8');origins['.streamlit/config.toml']='hosting bind; CORS/XSRF and error redaction preserved'
 notices="""# Third-party attribution and academic-use restrictions

This is noncommercial academic decision support, not operational advice or publisher endorsement. Preserve attribution, source qualifications and restrictions. Public availability is not blanket commercial-use permission.

- DataCo: Constante, Silva and Pereira, DataCo SMART SUPPLY CHAIN FOR BIG DATA ANALYSIS, Mendeley Data v5, https://data.mendeley.com/datasets/8gx2fvg2k6/5 ; source metadata: CC BY 4.0, https://creativecommons.org/licenses/by/4.0/ .
- India-Nepal: Mendeley Data v1, https://data.mendeley.com/datasets/psv6b4zy9f/1 ; source metadata: CC BY 4.0. Retain source authors/citation details in acquisition manifests and the source page.
- CrisisMMD: QCRI/CrisisMMD, https://huggingface.co/datasets/QCRI/CrisisMMD ; pinned revision and attribution in replay/model metadata. CC BY-NC-SA 4.0, https://creativecommons.org/licenses/by-nc-sa/4.0/ . Noncommercial/share-alike restrictions retained; not relicensed as unrestricted code.
- Embeddings: sentence-transformers/all-MiniLM-L6-v2, revision 1110a243fdf4706b3f48f1d95db1a4f5529b4d41, https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2 ; model card identifies Apache-2.0. Pinned model card included beside weights. Dependency packages retain their own licenses.
- Logistics Cluster Logistics Operational Guide (LOG): nine selected chapters from one publication, https://log.logcluster.org/ . Academic/noncommercial attribution/disclaimer terms: https://logcluster.org/en/terms-of-use . No endorsement; separately attributed images/attachments are not granted blanket permission.
- IFRC, Public awareness and public education for disaster risk reduction: key messages (2018), https://www.ifrc.org/sites/default/files/PAPE-2.0-English.pdf ; selected text rows only. Recorded PDF page176 copying notice permits noncommercial copying with attribution; third-party photos/maps/icons need separate review. No IFRC endorsement or current jurisdictional applicability claim.

Runtime RAG contains LOG and selected IFRC excerpts plus project-authored references. Acquired-but-unindexed source metadata does not mean other full publications are indexed or endorsed. Raw training data, personal customer fields and neural research checkpoints are excluded. Replay original dates/outcomes do not establish real shipment-disaster links; no linked media is fetched.

Third-party workshop notebooks remain local pending redistribution review; project-authored notebook versions, code and documents are included. User-provided project proposal PDFs are included. Packaging does not invent an MIT/open-source license for the authors' code. Source restrictions also apply to downstream dataset-derived artifacts/reports.
"""
 (target/'THIRD_PARTY_NOTICES.md').write_text(notices,encoding='utf-8');origins['THIRD_PARTY_NOTICES.md']='attribution and restrictions'
 from importlib.metadata import distribution
 package=distribution('sentence-transformers');license_file=next((package.locate_file(item) for item in package.files if item.name=='LICENSE' and 'licenses' in str(item)),None)
 if license_file is not None:
  license_text=license_file.read_text(encoding='utf-8')
  if 'Apache License' in license_text:
   folder=target/'LICENSES';folder.mkdir(exist_ok=True);(folder/'MiniLM-Apache-2.0.txt').write_text(license_text,encoding='utf-8');origins['LICENSES/MiniLM-Apache-2.0.txt']='standard Apache-2.0 text from installed Apache-licensed distribution'

 manifest={'schema_version':1,'release_id':policy['release_id'],'entrypoint':'launch_cloud.py','python_minor':'3.13','files':{},'copied_without_hardlinks':True,'exclusions':['environments/caches','Secrets/.env','full raw/prepared training data','unselected/neural checkpoints','third-party workshop notebooks pending rights review'],'hosted_acceptance':False}
 for path in sorted(target.rglob('*')):
  if path.is_file():
   relative=path.relative_to(target).as_posix();manifest['files'][relative]={'bytes':path.stat().st_size,'sha256':file_sha(path),'origin':origins.get(relative,'generated')}
 raw=(json.dumps(manifest,indent=2,ensure_ascii=False)+'\n').encode();(target/'runtime-manifest.json').write_bytes(raw);digest=hashlib.sha256(raw).hexdigest()
 launch="""# Cloud entry point: integrity before authenticated application startup.
from pathlib import Path
import sys,json,hashlib
import streamlit as st
ROOT=Path(__file__).resolve().parent
EXPECTED_MANIFEST="""+repr(digest)+"""
@st.cache_resource(show_spinner=False)
def verified(signatures):
 from importlib.util import spec_from_file_location,module_from_spec
 spec=spec_from_file_location('release_integrity',ROOT/'scripts/build_runtime_release.py');module=module_from_spec(spec);spec.loader.exec_module(module)
 return module.verify_tree(ROOT,full=True)
try:
 raw=(ROOT/'runtime-manifest.json').read_bytes()
 if hashlib.sha256(raw).hexdigest()!=EXPECTED_MANIFEST:raise ValueError('Manifest binding differs')
 manifest=json.loads(raw);signatures=[]
 for relative in manifest['files']:
  value=(ROOT/relative).stat();signatures.append((relative,value.st_size,value.st_mtime_ns,value.st_ctime_ns))
 verified(tuple(signatures))
except Exception:
 st.error('RELEASE_INTEGRITY: Packaged files differ or are missing; no substitute model/index is downloaded.');st.stop()
sys.path.insert(0,str(ROOT/'src'))
from chainshield.dashboard.release.app import main
main(ROOT)
"""
 (target/'launch_cloud.py').write_text(launch,encoding='utf-8');ast.parse(launch)
 result=verify_tree(target);result.update(output=str(target),files=len(manifest['files'])+2,total_bytes=sum(x['bytes'] for x in manifest['files'].values())+len(raw)+len(launch.encode()),largest_files=sorted([{'path':key,'bytes':row['bytes']} for key,row in manifest['files'].items()],key=lambda x:x['bytes'],reverse=True)[:8],manifest_sha256=digest,publication_scan=scan,git_initialized=False,deployed=False)
 (evidence/'build-summary.json').write_text(json.dumps(result,indent=2),encoding='utf-8');print(json.dumps({key:result[key] for key in ['files','total_bytes','largest_files','manifest_sha256','git_initialized','deployed']}));return result

def refresh_release(root):
 root=Path(root).resolve();policy=json.loads((root/POLICY).read_text());target=safe_path(root,policy['output_directory']);verify_tree(target);manifest=json.loads((target/'runtime-manifest.json').read_text(encoding='utf-8'));changed=[]
 copies=['scripts/build_runtime_release.py','scripts/verify_runtime_release.py','tests/test_runtime_release.py','docs/deployment/streamlit-release.md','configs/deployment/runtime-release.v1.json','configs/research-v2/work-register.json','docs/research-v2/work-register.md']
 copies += [path.relative_to(root).as_posix() for path in (root/'artifacts/deployment/release-v1').glob('*.json') if path.name not in {'build-summary.json','final-candidate-verification.json'}]
 for relative in copies:
  source=safe_path(root,relative);destination=safe_path(target,relative);destination.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source,destination);manifest['files'][relative]={'bytes':destination.stat().st_size,'sha256':file_sha(destination),'origin':'approved release documentation/evidence/packaging update'};changed.append(relative)
 readme=target/'README.md';prefix=readme.read_bytes().split(b'\n\n---\n\n',1)[0]+b'\n\n---\n\n';readme.write_bytes(prefix+(root/'README.md').read_bytes());manifest['files']['README.md']={'bytes':readme.stat().st_size,'sha256':file_sha(readme),'origin':'generated introduction + complete latest original README'}
 (target/'.gitattributes').write_bytes(b'* -text\n');manifest['files']['.gitattributes']={'bytes':8,'sha256':file_sha(target/'.gitattributes'),'origin':'byte-preserving checkout for frozen hashes'}
 actions=json.loads((root/'artifacts/deployment/release-v1/github-action-metadata.json').read_text());pins={row['repository']:row for row in actions}
 workflow='name: ChainShield Linux verification\n"on":\n  workflow_dispatch:\npermissions:\n  contents: read\njobs:\n  runtime:\n    runs-on: ubuntu-24.04\n    timeout-minutes: 20\n    steps:\n'
 workflow+='      - uses: actions/checkout@'+pins['actions/checkout']['commit_sha']+' # '+pins['actions/checkout']['release']+'\n        with:\n          persist-credentials: false\n'
 workflow+='      - uses: actions/setup-python@'+pins['actions/setup-python']['commit_sha']+' # '+pins['actions/setup-python']['release']+'\n        with:\n          python-version: "3.13"\n'
 workflow+='      - name: Install pinned CPU runtime\n        run: python -m pip install -r requirements.txt\n      - name: Verify packaged hashes\n        run: python -B scripts/build_runtime_release.py --verify --root .\n      - name: Exercise actual models, retrieval, agents and reports\n        run: python -B scripts/verify_runtime_release.py --root . --output linux-runtime-probe.json\n'
 workflow+='      - uses: actions/upload-artifact@'+pins['actions/upload-artifact']['commit_sha']+' # '+pins['actions/upload-artifact']['release']+'\n        with:\n          name: linux-runtime-probe\n          path: linux-runtime-probe.json\n          retention-days: 7\n'
 folder=target/'.github/workflows';folder.mkdir(parents=True,exist_ok=True);path=folder/'verify-release.yml';path.write_text(workflow,encoding='utf-8');relative=path.relative_to(target).as_posix();manifest['files'][relative]={'bytes':path.stat().st_size,'sha256':file_sha(path),'origin':'manual-only Linux verification; workflow not executed'}
 raw=(json.dumps(manifest,indent=2,ensure_ascii=False)+'\n').encode();(target/'runtime-manifest.json').write_bytes(raw);digest=hashlib.sha256(raw).hexdigest();launcher=target/'launch_cloud.py';code=launcher.read_text(encoding='utf-8');code,count=re.subn(r"(?m)^EXPECTED_MANIFEST=.*$",'EXPECTED_MANIFEST='+repr(digest),code);assert count==1;launcher.write_text(code,encoding='utf-8');verify_tree(target)
 return {'updated_files':changed,'manifest_sha256':digest,'source_application_files_changed':False,'workflow_executed':False,'git_configuration_modified':False}

if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('--root',type=Path,default=ROOT);parser.add_argument('--output');parser.add_argument('--verify',action='store_true');args=parser.parse_args()
 print(json.dumps(verify_tree(args.root))) if args.verify else build(args.root,args.output)
