@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
set "DMKP_INSTALL_FILE=%~f0"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PYTHONHOME="
set "PYTHONPATH="
powershell.exe -NoLogo -NoProfile -NonInteractive -Command "$t=[IO.File]::ReadAllText($env:DMKP_INSTALL_FILE); & ([scriptblock]::Create(($t -split '(?m)^#@@(?:PS|PY)@@\r?$')[1]))"
set "rc=%errorlevel%"
popd
if not "%rc%"=="0" echo [ERROR] Installation failed. Check the message above.
if not "%DMKP_NO_PAUSE%"=="1" pause
exit /b %rc%
#@@PS@@
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
$log=Join-Path $env:TEMP ('DMKP-install-'+[guid]::NewGuid().ToString('N')+'.log')
$env:DMKP_INSTALL_LOG=$log
function Note($s) {
    Write-Host $s
    [IO.File]::AppendAllText($log, "$s"+[Environment]::NewLine)
}
function TestPython($exe,$opts) {
    $ErrorActionPreference='Continue'
    try {
        & $exe @opts -c "import sys,venv,ensurepip;sys.exit(sys.version_info < (3,10))" *> $null
        return ($LASTEXITCODE -eq 0)
    } catch { return $false }
}
try {
    Note "安装日志 $log"
    Note '[1/5] 检查项目和 Python 环境'
    foreach ($f in 'requirements.txt','server/app.py','web/package.json','web/package-lock.json') {
        if (!(Test-Path -LiteralPath $f -PathType Leaf)) { throw "缺少 $f，请完整解压项目并将 BAT 放在根目录。" }
    }
    $py='.\.venv\Scripts\python.exe'
    if (!(TestPython $py @())) {
        $base=$null
        $opts=@()
        $local=Join-Path $env:LOCALAPPDATA 'DM-KP\Python312'
        foreach ($p in @("$local\python.exe",'.\runtime\python\python.exe','py.exe','python.exe','python3.exe')) {
            $opts=@()
            if ($p -eq 'py.exe') { $opts=@('-3') }
            if (TestPython $p $opts) { $base=$p; break }
        }
        if (!$base) {
            Note '下载 Python 3.12.10，若失败请手动安装 Python 3.12 后重试。'
            $arch=$env:PROCESSOR_ARCHITECTURE
            if ($env:PROCESSOR_ARCHITEW6432) { $arch=$env:PROCESSOR_ARCHITEW6432 }
            if ($arch -notin 'AMD64','ARM64') { throw '请手动安装 64 位 Python。' }
            $url='https://www.python.org/ftp/python/3.12.10/python-3.12.10-'+$arch.ToLowerInvariant()+'.exe'
            $installer=$log+'.exe'
            [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12
            Invoke-WebRequest -Uri $url -UseBasicParsing -OutFile $installer -TimeoutSec 240
            $sig=Get-AuthenticodeSignature -LiteralPath $installer
            if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch 'Python Software Foundation') { throw 'Python 安装程序签名校验失败。' }
            $flags='/quiet InstallAllUsers=0 PrependPath=0 Include_pip=1 Include_test=0 Include_launcher=0 AssociateFiles=0 Shortcuts=0 TargetDir="'+$local+'"'
            $proc=Start-Process -FilePath $installer -ArgumentList $flags -Wait -PassThru
            Remove-Item -LiteralPath $installer
            $base="$local\python.exe"
            $opts=@()
            if (!(TestPython $base $opts)) { throw "Python 自动安装失败，退出码 $($proc.ExitCode)，请手动安装后重试。" }
        }
        if (Test-Path -LiteralPath '.venv') {
            $backup='.venv.bak-'+[guid]::NewGuid().ToString('N')
            Note "旧环境不可用，保留在 $backup，勿提交到 Git。"
            Rename-Item -LiteralPath '.venv' -NewName $backup
        }
        & $base @opts -m venv .venv
        if ($LASTEXITCODE -ne 0) { throw '创建虚拟环境失败，请检查文件夹权限和磁盘空间。' }
    }
    & $py -c "import os,pathlib; p=pathlib.Path(os.environ['DMKP_INSTALL_FILE']);exec(compile(p.read_text(encoding='utf8').rsplit('#@@PY@@',1)[1],str(p),'exec'))"
    exit $LASTEXITCODE
} catch {
    Note ("失败 "+$_.Exception.Message)
    exit 1
}
#@@PY@@
import hashlib, os, platform, re, shutil, subprocess, sys, tempfile, urllib.request, zipfile
from pathlib import Path
root=Path.cwd()
web=root/'web'
log=Path(os.environ['DMKP_INSTALL_LOG'])
def note(s):
    print(s,flush=True)
    with log.open('a',encoding='utf8') as f: print(s,file=f)
def run(cmd,cwd=root,env=None):
    with log.open('ab') as f:
        return subprocess.run(cmd,cwd=cwd,env=env,stdout=f,stderr=subprocess.STDOUT).returncode==0
def require(ok,msg):
    if not ok: raise RuntimeError(msg)
def check_folder(folder):
    folder.mkdir(exist_ok=True,parents=True)
    with tempfile.NamedTemporaryFile(dir=folder) as f:
        f.write(b'OK')
def node_tools(exe):
    if not exe or not Path(exe).is_file(): return None
    cli=Path(exe).parent/'node_modules/npm/bin/npm-cli.js'
    if not cli.is_file(): return None
    try:
        v=subprocess.check_output([exe,'-v'],timeout=10,text=True).strip()
        if int(v[1:].split('.')[0])<22 or not run([exe,cli,'-v']): return None
    except (OSError,ValueError,subprocess.SubprocessError): return None
    note('使用 Node.js '+v)
    return [str(exe),str(cli)]
def get_node():
    arch='arm64' if platform.machine().lower() in ('arm64','aarch64') else 'x64'
    cache=Path(os.environ['LOCALAPPDATA'])/'DM-KP'/('node22-'+arch)
    tools=node_tools(shutil.which('node.exe')) or node_tools(cache/'node.exe')
    if tools: return tools
    note('下载 Node.js 22 便携版。若下载失败，请手动安装 Node.js 22 或 24 LTS（含 npm）后重试。')
    url='https://nodejs.org/dist/latest-v22.x/'
    with urllib.request.urlopen(url+'SHASUMS256.txt',timeout=60) as r:
        manifest=r.read().decode('ascii')
    match=re.search(r'(?m)^([a-f0-9]{64})\s+(node-v22\.\d+\.\d+-win-'+arch+r'\.zip)\s*$',manifest)
    require(match,'未找到对应架构的 Node.js 校验记录')
    digest,name=match.groups()
    cache.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache.parent) as tmp:
        archive=Path(tmp)/name
        with urllib.request.urlopen(url+name,timeout=180) as r,archive.open('wb') as f:
            shutil.copyfileobj(r,f)
        require(hashlib.sha256(archive.read_bytes()).hexdigest()==digest,'Node.js 文件校验失败')
        with zipfile.ZipFile(archive) as z: z.extractall(tmp)
        src=Path(tmp)/name[:-4]
        require(node_tools(src/'node.exe'),'Node.js 解压后无法运行')
        if cache.exists(): cache.rename(cache.with_name(cache.name+'-old-'+log.stem))
        src.rename(cache)
    return node_tools(cache/'node.exe')
def install():
    note('[2/5] 检查数据目录并安装 Python 依赖，可能需要几分钟')
    data=Path(os.getenv('DMKP_DATA_DIR','').strip() or root/'data')
    for folder in (root,web,data,data/'trpg',data/'works'): check_folder(folder)
    pip=[sys.executable,'-m','pip']
    require(run(pip+['--version']) or run([sys.executable,'-m','ensurepip','--upgrade']),'pip 不可用')
    cmd=pip+['install','--disable-pip-version-check','-r','requirements.txt']
    if not run(cmd):
        note('默认源失败，改用清华镜像')
        require(run(cmd+['-i','https://pypi.tuna.tsinghua.edu.cn/simple']),'Python 依赖安装失败')
    require(run(pip+['check']),'Python 依赖冲突')
    note('[3/5] 检查 Node.js 和 npm，按锁文件重新安装前端依赖')
    npm=get_node()
    require(npm,'Node.js 不可用')
    os.environ['PATH']=str(Path(npm[0]).parent)+os.pathsep+os.environ['PATH']
    cmd=npm+['ci','--include=dev','--no-audit','--no-fund','--fetch-retries=1']
    if not run(cmd,web):
        note('npm ci 失败，改用国内镜像重试')
        require(run(cmd+['--registry=https://registry.npmmirror.com'],web),'前端依赖安装失败，请查看日志')
    note('[4/5] 构建前端')
    require(run(npm+['run','build'],web) and (web/'dist/index.html').is_file(),'前端构建失败')
    note('[5/5] 检查配置及后端健康接口')
    if not Path('.env').exists() and Path('.env.example').is_file():
        with open('.env','xb') as f: f.write(Path('.env.example').read_bytes())
    code="from fastapi.testclient import TestClient; from server.app import app; import sys; sys.exit(TestClient(app).get('/api/health').status_code!=200)"
    with tempfile.TemporaryDirectory() as d:
        require(run([sys.executable,'-c',code],env=dict(os.environ,DMKP_FAKE_LLM='1',DMKP_DATA_DIR=d)),'后端健康检查失败')
    note('[OK] 安装完成，请双击 启动跑团平台.bat')
try: install()
except Exception as exc:
    note('安装失败 '+str(exc))
    note('详细日志 '+str(log))
    sys.exit(1)
