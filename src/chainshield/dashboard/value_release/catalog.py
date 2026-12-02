"""Read-only, parameterized access to sanitized research catalogs."""
from pathlib import Path
import hashlib,json,sqlite3,gzip,threading
from contextlib import contextmanager
_EXPAND_LOCK=threading.RLock()
from chainshield.services.types import ServiceFault
DATASETS=('dataco','india_nepal','crisismmd')
FILTERS={'partition':'partition','country':'country','region':'region','shipping_mode':'shipping_mode','event':'event'}
class Catalog:
 def __init__(self,root,verify=True):
  self.root=Path(root).resolve();self.path=self.root/'data/reviewer/catalog.sqlite3'
  manifest=self.root/'data/reviewer/manifest.json'
  if not manifest.exists():raise ServiceFault('CATALOG_MISSING','Build reviewer catalogs before starting the application')
  self.manifest=json.loads(manifest.read_text(encoding='utf-8'))
  with _EXPAND_LOCK:
   if not self.path.exists():
    compressed=self.root/'data/reviewer/catalog.sqlite3.gz'
    if not compressed.exists():raise ServiceFault('CATALOG_MISSING','Reviewer catalog asset is missing')
    with compressed.open('rb') as stream:actual=hashlib.file_digest(stream,'sha256').hexdigest()
    if actual!=self.manifest.get('compressed_sha256'):raise ServiceFault('CATALOG_INTEGRITY','Compressed catalog hash does not match')
    temp=self.path.with_suffix('.expanding')
    expected=self.manifest.get('database_bytes',0)
    if type(expected) is not int or not 0<expected<250_000_000:raise ServiceFault('CATALOG_INTEGRITY','Unsupported catalog expansion size')
    total=0
    with gzip.open(compressed,'rb') as source,temp.open('xb') as target:
     while block:=source.read(1024*1024):
      total+=len(block)
      if total>expected:raise ServiceFault('CATALOG_INTEGRITY','Catalog expansion exceeded its declared size')
      target.write(block)
    with temp.open('rb') as stream:actual=hashlib.file_digest(stream,'sha256').hexdigest()
    if total!=expected or actual!=self.manifest['database_sha256']:raise ServiceFault('CATALOG_INTEGRITY','Expanded catalog does not match')
    temp.replace(self.path)
  if verify:
   with self.path.open('rb') as stream:actual=hashlib.file_digest(stream,'sha256').hexdigest()
   if actual!=self.manifest['database_sha256']:raise ServiceFault('CATALOG_INTEGRITY','Catalog differs from its build manifest')

 @contextmanager
 def connect(self):
  db=sqlite3.connect(self.path.as_uri()+'?mode=ro',uri=True);db.row_factory=sqlite3.Row;db.execute('PRAGMA query_only=ON')
  try:yield db
  finally:db.close()
 def _where(self,dataset,filters=None,query=''):
  if dataset not in DATASETS:raise ServiceFault('CATALOG_DATASET','Choose a supported dataset')
  clauses=['dataset=?'];args=[dataset]
  for key,value in (filters or {}).items():
   if key not in FILTERS:raise ServiceFault('CATALOG_FILTER','Unsupported catalog filter')
   if value not in ('',None,'All'):
    clauses.append(FILTERS[key]+'=?');args.append(str(value))
  if query:
   if not isinstance(query,str) or len(query)>200:raise ServiceFault('CATALOG_QUERY','Search at most 200 characters')
   clauses.append("(id LIKE ? ESCAPE '!' OR text LIKE ? ESCAPE '!')");escaped=query.replace('!','!!').replace('%','!%').replace('_','!_');args.extend(['%'+escaped+'%']*2)
  return ' AND '.join(clauses),args
 def search(self,dataset,filters=None,query='',limit=50,offset=0):
  if type(limit) is not int or not 1<=limit<=200 or type(offset) is not int or offset<0:raise ServiceFault('CATALOG_PAGE','Invalid page bounds')
  where,args=self._where(dataset,filters,query)
  with self.connect() as db:
   total=db.execute('SELECT count(*) FROM records WHERE '+where,args).fetchone()[0]
   rows=db.execute('SELECT payload FROM records WHERE '+where+' ORDER BY id LIMIT ? OFFSET ?',args+[limit,offset]).fetchall()
  return {'total':total,'rows':[json.loads(x[0]) for x in rows]}
 def get(self,dataset,identifier):
  if dataset not in DATASETS or not isinstance(identifier,str):raise ServiceFault('CATALOG_RECORD','Invalid record reference')
  with self.connect() as db:row=db.execute('SELECT payload FROM records WHERE dataset=? AND id=?',(dataset,identifier)).fetchone()
  if row is None:raise ServiceFault('CATALOG_RECORD','Record not found in this source catalog')
  return json.loads(row[0])
 def options(self,dataset,field):
  if dataset not in DATASETS or field not in FILTERS:raise ServiceFault('CATALOG_FILTER','Unsupported catalog field')
  with self.connect() as db:return [x[0] for x in db.execute('SELECT DISTINCT '+FILTERS[field]+' FROM records WHERE dataset=? AND '+FILTERS[field]+" != '' ORDER BY 1",(dataset,))]
 def aggregates(self,dataset,field,filters=None):
  if field not in {'date','partition','country','region','shipping_mode','event'}:raise ServiceFault('CATALOG_FILTER','Unsupported aggregate')
  where,args=self._where(dataset,filters)
  with self.connect() as db:return [{'category':x[0],'records':x[1]} for x in db.execute('SELECT '+field+', count(*) FROM records WHERE '+where+' GROUP BY '+field+' ORDER BY 1',args)]
 def shipping_heatmap(self,filters=None):
  where,args=self._where('dataco',filters)
  with self.connect() as db:return [dict(x) for x in db.execute('SELECT region,shipping_mode,count(*) AS records FROM records WHERE '+where+' GROUP BY region,shipping_mode ORDER BY region,shipping_mode',args)]
