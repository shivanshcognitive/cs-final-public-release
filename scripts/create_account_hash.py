"""Print an account TOML snippet; never write credentials or reveal a password."""
from pathlib import Path
import sys,getpass
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from chainshield.dashboard.release.auth import password_hash,ACCOUNTS,ROLES
if __name__=='__main__':
 account=input('Business account ID: ').strip()
 if account not in ACCOUNTS:raise SystemExit('Unrecognized fixed account ID')
 role=input('Role: ').strip()
 if role not in ROLES:raise SystemExit('Unrecognized role')
 password=getpass.getpass('Password (12-256 characters; hidden): ')
 if password!=getpass.getpass('Confirm password (hidden): '):raise SystemExit('Passwords differ')
 encoded=password_hash(password);password=''
 print('\n[accounts.'+account+']\npassword_hash = "'+encoded+'"\nrole = "'+role+'"\nenabled = true')
