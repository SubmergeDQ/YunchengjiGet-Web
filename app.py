from flask import Flask, request, jsonify, send_file, render_template, session, g, make_response
from flask_compress import Compress
import os
import uuid
import tempfile
import shutil
import logging
import json
import datetime
import secrets
import hashlib
import html
from logging.handlers import RotatingFileHandler
import api
from crypto_utils import crypto_manager
from functools import wraps

app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024
app.config['SECRET_KEY'] = secrets.token_urlsafe(32)
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SECURE'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'

# 配置 Flask-Compress 压缩
app.config['COMPRESS_ALGORITHM'] = 'gzip'
app.config['COMPRESS_LEVEL'] = 6
app.config['COMPRESS_MIMETYPES'] = [
    'text/html',
    'text/css',
    'application/javascript',
    'application/json'
]
compress = Compress(app)

user_permissions = {}
login_attempts = {}
ip_ban_list = {}
code_attempts = {}
code_ip_ban_list = {}
admin_credentials_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', '.admin_credentials')
admin_ycj_bindings_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', '.admin_ycj_bindings')
codes_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'key.txt')
code_usage_logs = []
cached_codes = None
exam_ids_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'exam_ids.json')
cached_exam_ids = None

base_dir = os.path.dirname(os.path.abspath(__file__))
logs_dir = os.path.join(base_dir, 'logs')
data_dir = os.path.join(base_dir, 'data')

if not os.path.exists(logs_dir):
    os.mkdir(logs_dir)

if not os.path.exists(data_dir):
    os.mkdir(data_dir)

import threading
sessions_lock = threading.Lock()

sessions_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', '.sessions.json')
_ycj_cache = {}  # 内存中存储 YunchengjiAPI 对象

class SessionManager:
    """Session 管理器 - 混合存储：文件存储元数据，内存存储 API 对象"""
    
    def __init__(self, filepath):
        self.filepath = filepath
    
    def _load(self):
        """从文件加载 session 元数据"""
        try:
            if os.path.exists(self.filepath):
                with open(self.filepath, 'r', encoding='utf-8') as f:
                    return json.load(f)
        except Exception as e:
            app.logger.error(f'加载 sessions 失败：{str(e)}')
        return {}
    
    def _save(self, data):
        """保存 session 元数据到文件"""
        try:
            with sessions_lock:
                with open(self.filepath, 'w', encoding='utf-8') as f:
                    json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            app.logger.error(f'保存 sessions 失败：{str(e)}')
    
    def get(self, session_id, default=None):
        """获取 session"""
        data = self._load()
        session_data = data.get(session_id, default)
        if session_data and session_id in _ycj_cache:
            session_data['ycj'] = _ycj_cache[session_id]
        return session_data
    
    def __contains__(self, session_id):
        """检查 session 是否存在"""
        data = self._load()
        return session_id in data
    
    def __getitem__(self, session_id):
        """获取 session（支持 sessions[id] 语法）"""
        data = self._load()
        session_data = data[session_id]
        if session_id in _ycj_cache:
            session_data['ycj'] = _ycj_cache[session_id]
        return session_data
    
    def __setitem__(self, session_id, value):
        """设置 session（支持 sessions[id] = value 语法）"""
        data = self._load()
        # 复制字典，避免修改原始数据
        value_copy = value.copy()
        # 分离 YunchengjiAPI 对象
        ycj = value_copy.pop('ycj', None)
        if ycj:
            _ycj_cache[session_id] = ycj
        data[session_id] = value_copy
        self._save(data)
    
    def __delitem__(self, session_id):
        """删除 session（支持 del sessions[id] 语法）"""
        data = self._load()
        if session_id in data:
            del data[session_id]
            self._save(data)
        if session_id in _ycj_cache:
            del _ycj_cache[session_id]
    
    def keys(self):
        """获取所有 session keys"""
        data = self._load()
        return data.keys()
    
    def pop(self, session_id, default=None):
        """删除并返回 session"""
        data = self._load()
        if session_id in data:
            value = data.pop(session_id)
            self._save(data)
            if session_id in _ycj_cache:
                value['ycj'] = _ycj_cache.pop(session_id)
            return value
        return default

sessions = SessionManager(sessions_file)

def load_admin_credentials():
    """加载管理员凭证（加密存储）"""
    if os.path.exists(admin_credentials_file):
        try:
            with open(admin_credentials_file, 'r', encoding='utf-8') as f:
                data = json.load(f)
                username = crypto_manager.decrypt(data.get('username', ''))
                password = crypto_manager.decrypt(data.get('password', ''))
                return username, password
        except Exception as e:
            app.logger.error(f'加载管理员凭证失败：{str(e)}')
    return 'admin', 'admin'

def save_admin_credentials(username, password):
    """保存管理员凭证（加密存储）"""
    try:
        data = {
            'username': crypto_manager.encrypt(username),
            'password': crypto_manager.encrypt(password)
        }
        with open(admin_credentials_file, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        app.logger.error(f'保存管理员凭证失败：{str(e)}')

admin_username, admin_password = load_admin_credentials()

def load_user_permissions():
    global user_permissions
    permission_file = 'data/user_permissions.json'
    if os.path.exists(permission_file):
        try:
            with open(permission_file, 'r', encoding='utf-8') as f:
                content = f.read().strip()
                if content:
                    user_permissions = json.loads(content)
                    for username, expiry_str in user_permissions.items():
                        user_permissions[username] = datetime.datetime.fromisoformat(expiry_str)
                else:
                    user_permissions = {}
        except Exception as e:
            app.logger.error(f'加载用户权限信息失败：{str(e)}')
            user_permissions = {}

def save_user_permissions():
    permission_file = 'data/user_permissions.json'
    try:
        permissions_to_save = {}
        for username, expiry_time in user_permissions.items():
            permissions_to_save[username] = expiry_time.isoformat()
        
        with open(permission_file, 'w', encoding='utf-8') as f:
            json.dump(permissions_to_save, f, ensure_ascii=False, indent=2)
    except Exception as e:
        app.logger.error(f'保存用户权限信息失败：{str(e)}')

def load_codes():
    """加载兑换码（支持解密）"""
    global cached_codes
    if cached_codes is not None:
        return cached_codes
    
    codes = []
    max_retries = 3
    retry_delay = 0.1
    
    for attempt in range(max_retries):
        try:
            if os.path.exists(codes_file):
                with open(codes_file, 'r', encoding='utf-8') as f:
                    content = f.read()
                    if not content.strip():
                        cached_codes = []
                        return []
                    
                    for line in content.splitlines():
                        line = line.strip()
                        if line:
                            if ',' in line:
                                encrypted_code, status = line.split(',', 1)
                                try:
                                    decrypted_code = crypto_manager.decrypt(encrypted_code.strip())
                                    codes.append({'code': decrypted_code, 'status': status.strip(), 'encrypted': encrypted_code.strip()})
                                except:
                                    codes.append({'code': encrypted_code.strip(), 'status': status.strip(), 'encrypted': encrypted_code.strip()})
                            else:
                                try:
                                    decrypted_code = crypto_manager.decrypt(line)
                                    codes.append({'code': decrypted_code, 'status': 'active', 'encrypted': line})
                                except:
                                    codes.append({'code': line, 'status': 'active', 'encrypted': line})
                
                cached_codes = codes
                app.logger.info(f'成功加载 {len(codes)} 个兑换码')
                return codes
            else:
                app.logger.warning(f'兑换码文件不存在：{codes_file}')
                cached_codes = []
                return []
        except Exception as e:
            app.logger.error(f'加载兑换码文件失败（尝试 {attempt + 1}/{max_retries}）: {str(e)}')
            if attempt == max_retries - 1:
                app.logger.error('多次尝试加载兑换码失败，返回空列表')
                cached_codes = []
                return []
            import time
            time.sleep(retry_delay)
    
    cached_codes = []
    return []

def load_exam_ids():
    """加载考试 ID 公示列表"""
    global cached_exam_ids
    if cached_exam_ids is not None:
        return cached_exam_ids
    
    if not os.path.exists(exam_ids_file):
        cached_exam_ids = []
        return []
    
    try:
        with open(exam_ids_file, 'r', encoding='utf-8') as f:
            content = f.read().strip()
            if not content:
                cached_exam_ids = []
                return []
            
            exam_ids = json.loads(content)
            cached_exam_ids = exam_ids
            return exam_ids
    except Exception as e:
        app.logger.error(f'加载考试 ID 失败：{str(e)}')
        cached_exam_ids = []
        return []

def save_exam_ids(exam_ids):
    """保存考试 ID 公示列表"""
    global cached_exam_ids
    try:
        with open(exam_ids_file, 'w', encoding='utf-8') as f:
            json.dump(exam_ids, f, ensure_ascii=False, indent=2)
        cached_exam_ids = exam_ids
        return True
    except Exception as e:
        app.logger.error(f'保存考试 ID 失败：{str(e)}')
        return False

def save_codes(codes):
    """保存兑换码（加密存储）"""
    global cached_codes
    try:
        with open(codes_file, 'w', encoding='utf-8') as f:
            for code_info in codes:
                encrypted_code = code_info.get('encrypted', crypto_manager.encrypt(code_info['code']))
                f.write(f"{encrypted_code},{code_info['status']}\n")
        
        cached_codes = codes
        app.logger.info(f'成功保存 {len(codes)} 个兑换码')
    except Exception as e:
        app.logger.error(f'保存兑换码文件失败：{str(e)}')
        raise

def load_code_usage_logs():
    global code_usage_logs
    log_file = 'data/code_usage_logs.json'
    if os.path.exists(log_file):
        try:
            with open(log_file, 'r', encoding='utf-8') as f:
                content = f.read().strip()
                if content:
                    code_usage_logs = json.loads(content)
        except Exception as e:
            app.logger.error(f'加载兑换码使用日志失败：{str(e)}')

def save_code_usage_logs():
    log_file = 'data/code_usage_logs.json'
    try:
        with open(log_file, 'w', encoding='utf-8') as f:
            json.dump(code_usage_logs, f, ensure_ascii=False, indent=2)
    except Exception as e:
        app.logger.error(f'保存兑换码使用日志失败：{str(e)}')

# 管理员云成绩账号绑定相关函数
def load_admin_ycj_bindings():
    """加载管理员云成绩账号绑定"""
    if os.path.exists(admin_ycj_bindings_file):
        try:
            with open(admin_ycj_bindings_file, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception as e:
            app.logger.error(f'加载管理员云成绩绑定失败：{str(e)}')
    return {}

def save_admin_ycj_bindings(bindings):
    """保存管理员云成绩账号绑定"""
    try:
        with open(admin_ycj_bindings_file, 'w', encoding='utf-8') as f:
            json.dump(bindings, f, ensure_ascii=False, indent=2)
        return True
    except Exception as e:
        app.logger.error(f'保存管理员云成绩绑定失败：{str(e)}')
        return False

load_user_permissions()
load_code_usage_logs()
load_codes()
app.logger.info('应用初始化完成')

def store_user_info(username, password, student_name, school_name=''):
    """存储用户信息（密码加密存储）"""
    user_data_file = 'data/user_info.json'
    
    user_data = []
    if os.path.exists(user_data_file):
        try:
            with open(user_data_file, 'r', encoding='utf-8') as f:
                user_data = json.load(f)
        except Exception as e:
            app.logger.error(f'读取用户数据文件失败：{str(e)}')
            user_data = []
    
    existing_user = next((user for user in user_data if user['username'] == username), None)
    
    encrypted_password = crypto_manager.encrypt(password)
    
    if existing_user:
        existing_user['password'] = encrypted_password
        existing_user['student_name'] = student_name
        existing_user['school_name'] = school_name
        existing_user['last_login'] = str(datetime.datetime.now())
    else:
        new_user = {
            'username': username,
            'password': encrypted_password,
            'student_name': student_name,
            'school_name': school_name,
            'first_login': str(datetime.datetime.now()),
            'last_login': str(datetime.datetime.now())
        }
        user_data.append(new_user)
    
    try:
        with open(user_data_file, 'w', encoding='utf-8') as f:
            json.dump(user_data, f, ensure_ascii=False, indent=2)
        app.logger.info(f'用户信息存储成功：{username}')
    except Exception as e:
        app.logger.error(f'写入用户数据文件失败：{str(e)}')

file_handler = RotatingFileHandler('logs/app.log', maxBytes=1048576, backupCount=5)
file_handler.setFormatter(logging.Formatter(
    '%(asctime)s %(levelname)s: %(message)s [in %(pathname)s:%(lineno)d]'
))
file_handler.setLevel(logging.INFO)

app.logger.addHandler(file_handler)
app.logger.setLevel(logging.INFO)

text1 = '{}  实际成绩：{:<7}/{:<7} 卷面成绩：{:<7}/{:<7} 班级排名：{:<3} 学校排名：{:<5} 全市排名：{:<6}'
text2 = '考生数  班级：{:<7} 学校：{:<7} 全市：{:<7}\n最高分  班级：{:<7} 学校：{:<7} 全市：{:<7}\n平均分  班级：{:<7} 学校：{:<7} 全市：{:<7}'
text3 = '题量  简单题：{:<7} 中等题：{:<7} 难题：{:<7}\n分值  简单题：{:<7} 中等题：{:<7} 难题：{:<7}\n丢分  简单题：{:<7} 中等题：{:<7} 难题：{:<7}\n得分  简单题：{:<7} 中等题：{:<7} 难题：{:<7}'
text4 = '{:<8} 得分：{:<5}/{:<5} 我的得分率：{:<7} 班得分率：{:<7} 校得分率：{:<7} 市得分率：{:<7}'

@app.after_request
def add_security_headers(response):
    """添加安全 HTTP 响应头"""
    response.headers['X-Frame-Options'] = 'SAMEORIGIN'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-XSS-Protection'] = '1; mode=block'
    response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; frame-ancestors 'self'; base-uri 'self'; form-action 'self'"
    response.headers['Permissions-Policy'] = "geolocation=(), microphone=(), camera=()"
    response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
    response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    response.headers['Pragma'] = 'no-cache'
    response.headers['Strict-Transport-Security'] = 'max-age=31536000; includeSubDomains'
    return response

@app.before_request
def check_file_access():
    """阻止直接访问敏感文件"""
    if request.path.endswith(('.json', '.txt', '.log', '.py', '.env')):
        if not request.path.startswith('/api/'):
            return jsonify({'error': '禁止访问'}), 403
    return None

def generate_csrf_token(session_id=None):
    """生成 CSRF Token"""
    if not session_id:
        return secrets.token_urlsafe(32)
    
    # 检查 session 是否存在
    if session_id not in sessions:
        return secrets.token_urlsafe(32)
    
    # 获取 session 数据
    data = sessions._load()
    if session_id not in data:
        return secrets.token_urlsafe(32)
    
    session_data = data[session_id]
    
    # 如果已有 csrf_token，直接返回
    if 'csrf_token' in session_data:
        return session_data['csrf_token']
    
    # 生成新的 csrf_token
    csrf_token = secrets.token_urlsafe(32)
    session_data['csrf_token'] = csrf_token
    data[session_id] = session_data
    sessions._save(data)
    
    return csrf_token

def validate_csrf_token(token, session_id=None):
    """验证 CSRF Token"""
    if not session_id:
        return False
    
    # 检查 session 是否存在
    if session_id not in sessions:
        return False
    
    # 获取 session 数据
    data = sessions._load()
    if session_id not in data:
        return False
    
    session_data = data[session_id]
    stored_token = session_data.get('csrf_token', '')
    
    if stored_token:
        return secrets.compare_digest(stored_token, token)
    return False

def csrf_required(f):
    """CSRF 验证装饰器"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if request.method == 'POST':
            session_id = request.headers.get('X-Session-ID')
            data = request.get_json() if request.is_json else {}
            csrf_token = data.get('csrf_token') or request.headers.get('X-CSRF-Token')
            if not csrf_token or not validate_csrf_token(csrf_token, session_id):
                return jsonify({'error': 'CSRF 验证失败，请刷新页面重试'}), 403
        return f(*args, **kwargs)
    return decorated_function

def check_ip_ban():
    """检查 IP 是否被封禁"""
    client_ip = request.remote_addr
    if client_ip in ip_ban_list:
        ban_expiry = ip_ban_list[client_ip]
        if datetime.datetime.now() < ban_expiry:
            remaining = int((ban_expiry - datetime.datetime.now()).total_seconds() / 60)
            return True, remaining
        else:
            del ip_ban_list[client_ip]
            if client_ip in login_attempts:
                del login_attempts[client_ip]
    return False, 0

def record_login_failure():
    """记录登录失败"""
    client_ip = request.remote_addr
    if client_ip not in login_attempts:
        login_attempts[client_ip] = 0
    login_attempts[client_ip] += 1
    
    if login_attempts[client_ip] >= 5:
        ip_ban_list[client_ip] = datetime.datetime.now() + datetime.timedelta(minutes=30)
        return True
    return False

def clear_login_failure():
    """清除登录失败记录"""
    client_ip = request.remote_addr
    if client_ip in login_attempts:
        del login_attempts[client_ip]

def check_code_ip_ban():
    """检查激活码验证IP是否被封禁"""
    client_ip = request.remote_addr
    if client_ip in code_ip_ban_list:
        ban_expiry = code_ip_ban_list[client_ip]
        if datetime.datetime.now() < ban_expiry:
            remaining = int((ban_expiry - datetime.datetime.now()).total_seconds() / 60)
            return True, remaining
        else:
            del code_ip_ban_list[client_ip]
            if client_ip in code_attempts:
                del code_attempts[client_ip]
    return False, 0

def record_code_failure():
    """记录激活码验证失败"""
    client_ip = request.remote_addr
    if client_ip not in code_attempts:
        code_attempts[client_ip] = 0
    code_attempts[client_ip] += 1
    
    if code_attempts[client_ip] >= 10:
        code_ip_ban_list[client_ip] = datetime.datetime.now() + datetime.timedelta(minutes=10)
        return True
    return False

def clear_code_failure():
    """清除激活码验证失败记录"""
    client_ip = request.remote_addr
    if client_ip in code_attempts:
        del code_attempts[client_ip]

@app.route('/api/csrf-token', methods=['GET'])
def get_csrf_token():
    """获取 CSRF Token"""
    return jsonify({'csrf_token': generate_csrf_token()})

@app.route('/')
def index():
    return render_template('index.html')

def check_user_permission(username):
    if username not in user_permissions:
        return False, None
    
    expiry_time = user_permissions[username]
    current_time = datetime.datetime.now()
    
    if current_time > expiry_time:
        del user_permissions[username]
        save_user_permissions()
        return False, None
    
    return True, expiry_time

@app.route('/api/login', methods=['POST'])
def login():
    client_ip = request.remote_addr
    is_banned, remaining = check_ip_ban()
    if is_banned:
        return jsonify({'error': f'登录失败次数过多，IP 已被封禁，请 {remaining} 分钟后重试'}), 429
    
    data = request.json
    
    if not data:
        return jsonify({'error': '请求数据为空'}), 400
    
    username = data.get('username')
    password = data.get('password')
    
    if not username or not password:
        return jsonify({'error': '用户名和密码不能为空'}), 400
    
    old_session_id = request.headers.get('X-Session-ID')
    
    if username == admin_username and password == admin_password:
        session_id = str(uuid.uuid4())
        sessions[session_id] = {'username': username, 'is_admin': True}
        if old_session_id and old_session_id in sessions:
            del sessions[old_session_id]
        app.logger.info(f'管理员登录成功：{username}')
        return jsonify({'session_id': session_id, 'username': username, 'is_admin': True, 'message': '管理员登录成功', 'csrf_token': generate_csrf_token(session_id)})
    
    session_id = str(uuid.uuid4())
    ycj = api.YunchengjiAPI(session_id)
    result = ycj.login(username, password)
    
    if result == -1:
        should_ban = record_login_failure()
        if should_ban:
            return jsonify({'error': '登录失败次数过多，IP 已被封禁 30 分钟'}), 429
        attempts_left = 5 - login_attempts.get(client_ip, 0)
        return jsonify({'error': f'用户名或密码错误，剩余尝试次数：{attempts_left}'}), 401
    
    clear_login_failure()
    
    exam_list = ycj.get_exam_list()
    student_name = '未知'
    school_name = ''
    if exam_list != -1 and len(exam_list) > 0:
        student_name = exam_list[0].get('studentname', '未知')
    
    try:
        user_info = ycj.get_user_info()
        if user_info:
            school_name = user_info.get('schoolname', '')
            if not student_name or student_name == '未知':
                student_name = user_info.get('childname', student_name)
    except Exception as e:
        app.logger.error(f'获取用户信息失败：{str(e)}')
    
    store_user_info(username, password, student_name, school_name)
    
    sessions[session_id] = {'ycj': ycj, 'username': username, 'is_admin': False}
    if old_session_id and old_session_id in sessions:
        del sessions[old_session_id]
    app.logger.info(f'用户登录成功：{username}, 考生姓名：{student_name}, 学校：{school_name}')
    
    has_permission, expiry_time = check_user_permission(username)
    permission_info = {
        'has_permission': has_permission,
        'expiry_time': expiry_time.isoformat() if expiry_time else None
    }
    
    return jsonify({'session_id': session_id, 'username': username, 'is_admin': False, 'message': '登录成功', 'student_name': student_name, 'school_name': school_name, 'permission': permission_info, 'csrf_token': generate_csrf_token(session_id)})

@app.route('/api/check-session', methods=['GET'])
def check_session():
    """检查 session 是否有效"""
    session_id = request.headers.get('X-Session-ID')
    
    if not session_id or session_id not in sessions:
        return jsonify({'valid': False, 'error': '会话无效或已过期'}), 401
    
    session_data = sessions[session_id]
    is_admin = session_data.get('is_admin', False)
    username = session_data.get('username', '')
    
    response_data = {
        'valid': True,
        'username': username,
        'is_admin': is_admin,
        'csrf_token': generate_csrf_token(session_id)
    }
    
    if not is_admin:
        has_permission, expiry_time = check_user_permission(username)
        response_data['permission'] = {
            'has_permission': has_permission,
            'expiry_time': expiry_time.isoformat() if expiry_time else None
        }
        
        user_data_file = 'data/user_info.json'
        if os.path.exists(user_data_file):
            try:
                with open(user_data_file, 'r', encoding='utf-8') as f:
                    user_data_list = json.load(f)
                    for user in user_data_list:
                        if user.get('username') == username:
                            response_data['student_name'] = user.get('student_name', '')
                            response_data['school_name'] = user.get('school_name', '')
                            break
            except Exception as e:
                app.logger.error(f'读取用户信息失败：{str(e)}')
    
    return jsonify(response_data)

@app.route('/api/exams', methods=['GET'])
def get_exams():
    session_id = request.headers.get('X-Session-ID')
    
    if not session_id or session_id not in sessions:
        return jsonify({'error': '未登录或会话已过期'}), 401
    
    ycj = sessions[session_id]['ycj']
    exam_list = ycj.get_exam_list()
    
    if exam_list == -1:
        return jsonify({'error': '获取考试列表失败'}), 500
    
    exams = []
    for exam in exam_list:
        app.logger.info(f'考试数据：{exam}')
        app.logger.info(f'考试 ID: {exam.get("id")}, 类型：{type(exam.get("id"))}')
        exams.append({
            'id': exam['id'],
            'desc': '{} {} {} {} {}'.format(
                html.escape(str(exam['studentname'])), 
                html.escape(str(exam['date'])), 
                html.escape(str(exam['examdesc'])), 
                html.escape(str(exam['examtypestr'])), 
                html.escape(str(exam['name']))
            )
        })
    
    app.logger.info(f'获取考试列表成功，共 {len(exams)} 场考试')
    return jsonify({'exams': exams})

@app.route('/api/exam/info/<exam_id>', methods=['GET'])
def get_exam_info(exam_id):
    session_id = request.headers.get('X-Session-ID')
    
    if not session_id or session_id not in sessions:
        return jsonify({'error': '未登录或会话已过期'}), 401
    
    ycj = sessions[session_id]['ycj']
    
    app.logger.info(f'查询考试信息，请求的 exam_id: {exam_id}, 类型：{type(exam_id)}')
    exam_id_int = int(exam_id)
    app.logger.info(f'转换后的 exam_id_int: {exam_id_int}')
    
    exam_list = ycj.get_exam_list()
    
    if exam_list == -1:
        return jsonify({'error': '获取考试列表失败'}), 500
    
    app.logger.info(f'考试列表中的所有 ID: {[exam["id"] for exam in exam_list]}')
    
    for exam in exam_list:
        if exam['id'] == exam_id_int:
            app.logger.info(f'从考试列表中找到匹配的考试：{exam}')
            return jsonify({
                'id': exam['id'],
                'name': html.escape(str(exam['name'])),
                'studentname': html.escape(str(exam['studentname'])),
                'date': html.escape(str(exam['date'])),
                'examdesc': html.escape(str(exam['examdesc'])),
                'examtypestr': html.escape(str(exam['examtypestr']))
            })
    
    username = sessions[session_id]['username']
    has_permission, _ = check_user_permission(username)
    if not has_permission:
        return jsonify({'error': '没有查询权限，请购买兑换码激活权限'}), 403
    
    app.logger.info(f'考试列表中未找到，尝试直接查询考试详情')
    try:
        exam_detail = ycj.get_exam_detail_total(exam_id_int)
        app.logger.info(f'直接查询的考试详情：{exam_detail}')
        
        if exam_detail and isinstance(exam_detail, dict):
            return jsonify({
                'id': exam_id_int,
                'name': html.escape(str(exam_detail.get('examName', '未知考试'))),
                'studentname': html.escape(str(exam_detail.get('studentname', '未知学生'))),
                'date': html.escape(str(exam_detail.get('examDate', ''))),
                'examdesc': html.escape(str(exam_detail.get('examDesc', ''))),
                'examtypestr': ''
            })
    except Exception as e:
        app.logger.error(f'直接查询考试详情时出错：{str(e)}')
    
    app.logger.error(f'未找到考试 ID: {exam_id_int}')
    return jsonify({'error': '未找到该考试'}), 404

@app.route('/api/exam/<exam_id>', methods=['GET'])
def get_exam_detail(exam_id):
    session_id = request.headers.get('X-Session-ID')
    
    if not session_id or session_id not in sessions:
        return jsonify({'error': '未登录或会话已过期'}), 401
    
    username = sessions[session_id]['username']
    has_permission, _ = check_user_permission(username)
    if not has_permission:
        return jsonify({'error': '没有查询权限，请购买兑换码激活权限'}), 403
    
    ycj = sessions[session_id]['ycj']
    output_format = request.args.get('format', 'xlsx')
    
    if output_format not in ['xlsx', 'txt']:
        output_format = 'xlsx'
    
    app.logger.info(f'请求考试详情，exam_id: {exam_id}, 类型：{type(exam_id)}')
    app.logger.info(f'当前 session_id: {session_id}')
    
    # 增加查询次数计数
    try:
        query_count_file = 'data/query_count.json'
        query_count = 0
        if os.path.exists(query_count_file):
            try:
                with open(query_count_file, 'r', encoding='utf-8') as f:
                    content = f.read().strip()
                    if content:  # 文件不为空
                        data = json.loads(content)
                        query_count = data.get('count', 0)
            except (json.JSONDecodeError, KeyError) as e:
                app.logger.warning(f'查询次数文件格式错误，重置为 0: {str(e)}')
                query_count = 0
        query_count += 1
        os.makedirs('data', exist_ok=True)
        with open(query_count_file, 'w', encoding='utf-8') as f:
            json.dump({'count': query_count}, f, ensure_ascii=False)
    except Exception as e:
        app.logger.error(f'更新查询次数时出错：{str(e)}')
    
    try:
        temp_dir = tempfile.mkdtemp()
        exam_detail_total = ycj.get_exam_detail_total(exam_id)
        
        app.logger.debug(f'exam_detail_total 类型：{type(exam_detail_total)}')
        
        if isinstance(exam_detail_total, str):
            app.logger.debug(f'检测到字符串响应，尝试解析为 JSON')
            try:
                exam_detail_total = json.loads(exam_detail_total)
                app.logger.debug(f'解析成功，新类型：{type(exam_detail_total)}')
            except json.JSONDecodeError:
                app.logger.error(f'无法解析字符串为 JSON: {exam_detail_total}')
                return jsonify({'error': '获取考试详情失败，数据格式错误'}), 500
        
        elif isinstance(exam_detail_total, bytes):
            app.logger.debug(f'检测到字节串响应，尝试解码并解析为 JSON')
            try:
                exam_detail_total = exam_detail_total.decode('utf-8')
                app.logger.debug(f'解码成功，新内容：{exam_detail_total}')
                exam_detail_total = json.loads(exam_detail_total)
                app.logger.debug(f'解析成功，新类型：{type(exam_detail_total)}')
            except Exception as e:
                app.logger.error(f'无法处理字节串响应：{str(e)}')
                return jsonify({'error': '获取考试详情失败，数据格式错误'}), 500
        
        elif not exam_detail_total:
            app.logger.debug(f'检测到空响应，返回空字典')
            exam_detail_total = {}
        
        app.logger.debug(f'最终类型：{type(exam_detail_total)}')
        app.logger.debug(f'最终内容：{exam_detail_total}')
        
        # 调试：输出 exam_detail_total 的所有键
        if isinstance(exam_detail_total, dict):
            app.logger.info(f'exam_detail_total 的键：{list(exam_detail_total.keys())}')
            # 输出关键字段的值
            for key in ['studentname', 'examName', 'examDesc', 'examTypeStr']:
                app.logger.info(f'{key}: {exam_detail_total.get(key, "不存在")}')
        
        if not isinstance(exam_detail_total, dict):
            app.logger.error(f'exam_detail_total 不是字典，而是 {type(exam_detail_total)}: {exam_detail_total}')
            return jsonify({'error': '获取考试详情失败，数据格式错误'}), 500
        
        # 构建完整的文件名：考生姓名 + 考试名称 + 考试描述 + 考试类型
        student_name = html.escape(str(exam_detail_total.get('studentname', '') or '未知'))
        exam_name = html.escape(str(exam_detail_total.get('examName', '') or '考试'))
        exam_desc = html.escape(str(exam_detail_total.get('examDesc', '') or ''))
        exam_type = html.escape(str(exam_detail_total.get('examTypeStr', '') or ''))
        
        # 记录日志以便调试
        app.logger.info(f'文件名组成：student_name={student_name}, exam_name={exam_name}, exam_desc={exam_desc}, exam_type={exam_type}')
        
        # 组合文件名各部分
        name_parts = [student_name, exam_name]
        if exam_desc and exam_desc not in ['', 'None', '未知']:
            name_parts.append(exam_desc)
        if exam_type and exam_type not in ['', 'None', '未知']:
            name_parts.append(exam_type)
        
        examName = '-'.join(name_parts)
        app.logger.info(f'最终文件名：{examName}')
        
        if output_format == 'txt':
            try:
                output = generate_txt_content(ycj, exam_id, exam_detail_total, examName)
                output_path = os.path.join(temp_dir, f"{examName}.txt")
                
                with open(output_path, 'w', encoding='utf-8') as f:
                    f.write('\n'.join(output))
                
                with open(output_path, 'rb') as f:
                    data = f.read()
                
                from urllib.parse import quote
                encoded_filename = quote(examName)
                
                response = make_response(data)
                response.headers['Content-Type'] = 'text/plain; charset=utf-8'
                response.headers['Content-Disposition'] = f"attachment; filename*=UTF-8''{encoded_filename}.txt"
                return response
            except Exception as e:
                app.logger.error(f'TXT 下载失败：{str(e)}')
                import traceback
                app.logger.error(traceback.format_exc())
                return jsonify({'error': f'TXT 下载失败：{str(e)}'}), 500
        else:
            output_path = generate_xlsx_file(ycj, exam_id, exam_detail_total, temp_dir, examName)
            
            try:
                with open(output_path, 'rb') as f:
                    data = f.read()
                
                from urllib.parse import quote
                encoded_filename = quote(examName)
                
                response = make_response(data)
                response.headers['Content-Type'] = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
                response.headers['Content-Disposition'] = f"attachment; filename*=UTF-8''{encoded_filename}.xlsx"
                return response
            except Exception as e:
                app.logger.error(f'Excel 下载失败：{str(e)}')
                import traceback
                app.logger.error(traceback.format_exc())
                return jsonify({'error': f'Excel 下载失败：{str(e)}'}), 500
        
    except Exception as e:
        app.logger.error(f'生成成绩单失败：{str(e)}')
        return jsonify({'error': str(e)}), 500
    finally:
        import threading
        def cleanup():
            import time
            time.sleep(60)
            shutil.rmtree(temp_dir, ignore_errors=True)
        threading.Thread(target=cleanup).start()

def generate_txt_content(ycj, exam_id, exam_detail_total, examName):
    output = [examName, '全科', '成绩单']
    
    try:
        app.logger.debug(f'exam_detail_total 结构：{exam_detail_total.keys()}')
        
        if 'stuOrder' not in exam_detail_total:
            app.logger.error(f'exam_detail_total 中没有 stuOrder 键')
            return output
        
        stu_order = exam_detail_total['stuOrder']
        app.logger.debug(f'stuOrder 类型：{type(stu_order)}')
        
        if not isinstance(stu_order, dict):
            app.logger.error(f'stuOrder 不是字典，而是 {type(stu_order)}: {stu_order}')
            return output
        
        if 'subjects' not in stu_order:
            app.logger.error(f'stuOrder 中没有 subjects 键')
            return output
        
        subjects = stu_order['subjects']
        app.logger.debug(f'subjects 类型：{type(subjects)}, 长度：{len(subjects)}')
        
        if not isinstance(subjects, list):
            app.logger.error(f'subjects 不是列表，而是 {type(subjects)}: {subjects}')
            return output
        
        for subject in subjects:
            app.logger.debug(f'处理科目：{subject}')
            if not isinstance(subject, dict):
                app.logger.error(f'subject 不是字典，而是 {type(subject)}: {subject}')
                continue
            
            output.append(text1.format(
                html.escape(str(subject.get('name', ''))), 
                str(html.escape(str(subject.get('score', '')))), str(html.escape(str(subject.get('fullScore', '')))),
                str(html.escape(str(subject.get('paperScore', '')))), str(html.escape(str(subject.get('fullScore', '')))),
                str(html.escape(str(subject.get('classOrder', '')))), str(html.escape(str(subject.get('schoolOrder', '')))), str(html.escape(str(subject.get('unionOrder', ''))))
            ))
    except Exception as e:
        app.logger.error(f'处理科目成绩时出错：{str(e)}')
        import traceback
        app.logger.error(traceback.format_exc())
        raise
    
    try:
        if 'scoreGap' not in stu_order:
            app.logger.error(f'stuOrder 中没有 scoreGap 键')
            output.append('分数差距')
            output.append('数据不可用')
        else:
            scoreGap = stu_order['scoreGap']
            app.logger.debug(f'scoreGap 类型：{type(scoreGap)}')
            
            if not isinstance(scoreGap, dict):
                app.logger.error(f'scoreGap 不是字典，而是 {type(scoreGap)}: {scoreGap}')
                output.append('分数差距')
                output.append('数据格式错误')
            else:
                output.append('分数差距')
                output.append(text2.format(
                    str(html.escape(str(scoreGap.get('classNum', '')))), str(html.escape(str(scoreGap.get('schoolNum', '')))), str(html.escape(str(scoreGap.get('unionNum', '')))),
                    str(html.escape(str(scoreGap.get('classTop', '')))), str(html.escape(str(scoreGap.get('schoolTop', '')))), str(html.escape(str(scoreGap.get('unionTop', '')))),
                    str(html.escape(str(scoreGap.get('classAvg', '')))), str(html.escape(str(scoreGap.get('schoolAvg', '')))), str(html.escape(str(scoreGap.get('unionAvg', ''))))
                ))
    except Exception as e:
        app.logger.error(f'处理分数差距时出错：{str(e)}')
        import traceback
        app.logger.error(traceback.format_exc())
        raise
    output.append('')
    
    subject_list = ycj.get_subject_list(exam_id)
    for subject in subject_list:
        output.append(html.escape(str(subject['name'])))
        try:
            subject_data = ycj.get_exam_detail_subject(exam_id, subject['id'])
            questions_data = ycj.get_exam_detail_subject_questions(exam_id, subject['id'])
            
            scoreGap = subject_data['stuOrder']['scoreGap']
            output.append('分数差距')
            output.append(text2.format(
                str(html.escape(str(scoreGap['classNum']))), str(html.escape(str(scoreGap['schoolNum']))), str(html.escape(str(scoreGap['unionNum']))),
                str(html.escape(str(scoreGap['classTop']))), str(html.escape(str(scoreGap['schoolTop']))), str(html.escape(str(scoreGap['unionTop']))),
                str(html.escape(str(scoreGap['classAvg']))), str(html.escape(str(scoreGap['schoolAvg']))), str(html.escape(str(scoreGap['unionAvg'])))
            ))
            
            output.append('难度失分分析')
            output.append(text3.format(
                str(html.escape(str(subject_data['loseScoreCount1']))), str(html.escape(str(subject_data['loseScoreCount2']))), str(html.escape(str(subject_data['loseScoreCount3']))),
                str(html.escape(str(subject_data['loseTotalScore1']))), str(html.escape(str(subject_data['loseTotalScore2']))), str(html.escape(str(subject_data['loseTotalScore3']))),
                str(html.escape(str(subject_data['loseScore1']))), str(html.escape(str(subject_data['loseScore2']))), str(html.escape(str(subject_data['loseScore3']))),
                str(html.escape(str(subject_data['loseTotalRateScore1']))), str(html.escape(str(subject_data['loseTotalRateScore2']))), str(html.escape(str(subject_data['loseTotalRateScore3'])))
            ))
            
            output.append('小分情况')
            for j in range(len(subject_data['questRates'])):
                quest_rate = subject_data['questRates'][j]
                question = questions_data[j]
                
                app.logger.debug(f'处理题目 {j}: questRates 类型={type(quest_rate)}, questions 类型={type(question)}')
                
                if not isinstance(quest_rate, dict):
                    app.logger.error(f'questRates[{j}] 不是字典，而是 {type(quest_rate)}: {quest_rate}')
                    continue
                    
                if not isinstance(question, dict):
                    app.logger.error(f'questions[{j}] 不是字典，而是 {type(question)}: {question}')
                    continue
                
                output.append(text4.format(
                    str(html.escape(str(quest_rate.get('title', '')))),
                    str(html.escape(str(question.get('score', '')))), str(html.escape(str(question.get('totalScore', '')))),
                    str(html.escape(str(quest_rate.get('scoreRate', '')))),
                    str(html.escape(str(quest_rate.get('classScoreRate', '')))),
                    str(html.escape(str(quest_rate.get('schoolScoreRate', '')))),
                    str(html.escape(str(quest_rate.get('unionScoreRate', ''))))
                ))
            output.append('')
        except Exception as e:
            app.logger.error(f'处理单科 {subject["name"]} 时出错：{str(e)}')
            raise
    
    return output

def generate_png_file(ycj, exam_id, exam_detail_total, temp_dir, examName):
    """生成新粗野主义风格的成绩单 PNG 图片"""
    from PIL import Image, ImageDraw, ImageFont
    
    # ========== 1. 初始化 ==========
    base_dir = os.path.dirname(os.path.abspath(__file__))
    font_path = os.path.join(base_dir, 'static', 'fonts', 'NotoSansSC-Regular.ttf')
    
    # 新粗野主义配色 - 大胆、高对比度
    COLOR_BG = '#FFEB3B'           # 亮黄色背景
    COLOR_PRIMARY = '#2C3E50'      # 深蓝色（表头、标签）
    COLOR_ACCENT_1 = '#FF6B6B'     # 珊瑚红
    COLOR_ACCENT_2 = '#4ECDC4'     # 青绿
    COLOR_ACCENT_3 = '#FFE66D'     # 明黄
    COLOR_BLACK = '#000000'        # 纯黑
    COLOR_WHITE = '#FFFFFF'        # 纯白
    COLOR_DARK = '#1A1A2E'         # 深色
    
    # 尺寸参数
    width = 1200
    border_width = 4
    padding = 30
    
    # 加载字体
    try:
        font_huge = ImageFont.truetype(font_path, 80)
        font_large = ImageFont.truetype(font_path, 48)
        font_medium = ImageFont.truetype(font_path, 32)
        font_normal = ImageFont.truetype(font_path, 26)
        font_small = ImageFont.truetype(font_path, 22)
        font_tiny = ImageFont.truetype(font_path, 18)
    except Exception as e:
        app.logger.error(f'加载字体失败：{str(e)}')
        font_huge = font_large = font_medium = font_normal = font_small = font_tiny = ImageFont.load_default()
    
    # 获取数据
    subjects = exam_detail_total.get('stuOrder', {}).get('subjects', [])
    subjects_count = len(subjects)
    student_name = exam_detail_total.get('studentname', '')
    school_name = exam_detail_total.get('schoolname', '')
    exam_name_only = exam_detail_total.get('examName', examName)
    scoreGap = exam_detail_total.get('stuOrder', {}).get('scoreGap', {})
    
    # 获取总分
    total_subject = None
    for subj in subjects:
        if subj.get('name') == '总分':
            total_subject = subj
            break
    
    # 计算高度
    header_height = 200
    table_row_height = 55
    stats_height = 180
    footer_height = 45  # 底部网址条
    gap = 40
    
    total_height = (padding + header_height + gap + 
                   (subjects_count + 1) * table_row_height + gap + 
                   stats_height + footer_height + padding)
    
    # 创建画布
    image = Image.new('RGB', (width, total_height), COLOR_BG)
    draw = ImageDraw.Draw(image)
    
    # ========== 新粗野主义装饰元素 ==========
    # 左上角大块红色
    draw.rectangle([0, 0, 200, 200], fill=COLOR_ACCENT_1, outline=COLOR_BLACK, width=border_width)
    # 右上角小块青色
    draw.rectangle([width-150, 0, width, 150], fill=COLOR_ACCENT_2, outline=COLOR_BLACK, width=border_width)
    # 左下角小装饰（缩小，避免遮挡底部）
    draw.rectangle([0, total_height-50, 50, total_height], fill=COLOR_ACCENT_3, outline=COLOR_BLACK, width=border_width)
    
    y = padding + 20
    
    # ========== 2. 头部区域 ==========
    # 成绩单标题 - 黑色粗边框白色背景
    title_box = [300, y, width-300, y+80]
    draw.rectangle(title_box, fill=COLOR_WHITE, outline=COLOR_BLACK, width=border_width)
    # 内部装饰线
    draw.rectangle([title_box[0]+6, title_box[1]+6, title_box[2]-6, title_box[3]-6], 
                   outline=COLOR_ACCENT_1, width=3)
    draw.text((width//2, y+40), "成 绩 单", fill=COLOR_BLACK, font=font_large, anchor='mm')
    y += 100
    
    # 考生信息 - 红色背景块
    info_height = 70
    info_box = [padding, y, width-padding, y+info_height]
    draw.rectangle(info_box, fill=COLOR_ACCENT_1, outline=COLOR_BLACK, width=border_width)
    info_text = f"{student_name}"
    if school_name:
        info_text += f"  |  {school_name}"
    draw.text((width//2, y+info_height//2), info_text, fill=COLOR_WHITE, font=font_medium, anchor='mm')
    y += info_height + 20
    
    # 考试名称 - 青色背景块
    exam_box = [padding+50, y, width-padding-50, y+50]
    draw.rectangle(exam_box, fill=COLOR_ACCENT_2, outline=COLOR_BLACK, width=border_width)
    # 根据长度选择字体
    if len(exam_name_only) > 40:
        draw.text((width//2, y+25), exam_name_only, fill=COLOR_BLACK, font=font_small, anchor='mm')
    else:
        draw.text((width//2, y+25), exam_name_only, fill=COLOR_BLACK, font=font_normal, anchor='mm')
    y += 70 + gap
    
    # ========== 3. 成绩表格 ==========
    # 表头 - 深蓝色背景
    col_widths = [130, 160, 160, 140, 140, 160, 200]  # 7 列
    table_width = sum(col_widths)
    start_x = (width - table_width) // 2
    
    headers = ['科目', '实际成绩', '卷面成绩', '班级排名', '学校排名', '全市排名', '对比平均']
    header_rect = [start_x, y, start_x+table_width, y+table_row_height]
    draw.rectangle(header_rect, fill=COLOR_PRIMARY, outline=COLOR_BLACK, width=border_width)
    
    x = start_x
    for i, h in enumerate(headers):
        draw.text((x+col_widths[i]//2, y+table_row_height//2), h, 
                 fill=COLOR_WHITE, font=font_normal, anchor='mm')
        x += col_widths[i]
    y += table_row_height
    
    # 表格内容
    for idx, subject in enumerate(subjects):
        # 交替背景色
        if idx % 2 == 0:
            bg_color = COLOR_WHITE
        else:
            bg_color = COLOR_ACCENT_3
        
        row_rect = [start_x, y, start_x+table_width, y+table_row_height]
        draw.rectangle(row_rect, fill=bg_color, outline=COLOR_BLACK, width=2)
        
        # 数据
        x = start_x
        data = [
            subject.get('name', ''),
            subject.get('score', ''),
            subject.get('paperScore', ''),
            subject.get('classOrder', ''),
            subject.get('schoolOrder', ''),
            subject.get('unionOrder', '')
        ]
        
        # 对比列
        subj_score = float(subject.get('score', 0) or 0)
        union_avg = float(scoreGap.get('unionAvg', 0) or 0)
        if subj_score > union_avg * 1.1:
            data.append("↑")
        elif subj_score < union_avg * 0.9:
            data.append("↓")
        else:
            data.append("-")
        
        for i, val in enumerate(data):
            # 排名列根据数值着色
            color = COLOR_BLACK
            if i in [3, 4, 5] and val:  # 排名列
                try:
                    order = int(val)
                    total = int(scoreGap.get('classNum' if i==3 else 'schoolNum' if i==4 else 'unionNum', 100))
                    pct = (order/total)*100
                    if pct <= 20:
                        color = '#27AE60'  # 绿色
                    elif pct >= 80:
                        color = '#E74C3C'  # 红色
                except:
                    pass
            
            draw.text((x+col_widths[i]//2, y+table_row_height//2), str(val), 
                     fill=color, font=font_small, anchor='mm')
            x += col_widths[i]
        
        y += table_row_height
    
    y += gap
    
    # ========== 4. 统计区域（每行一个统计项） ==========
    stats_start_y = y
    stats_box = [padding, stats_start_y, width-padding, stats_start_y+stats_height]
    draw.rectangle(stats_box, fill=COLOR_WHITE, outline=COLOR_BLACK, width=border_width)
    
    # 统计标题
    title_rect = [padding, stats_start_y, width-padding, stats_start_y+40]
    draw.rectangle(title_rect, fill=COLOR_ACCENT_1, outline=COLOR_BLACK, width=2)
    draw.text((width//2, stats_start_y+20), "考 试 统 计", fill=COLOR_WHITE, font=font_medium, anchor='mm')
    
    # 数据起始y坐标
    data_start_y = stats_start_y + 50
    
    # 统计数据 - 每行一个
    row_h = 40
    stats_data = [
        ("考生数", scoreGap.get('classNum','-'), scoreGap.get('schoolNum','-'), scoreGap.get('unionNum','-')),
        ("最高分", scoreGap.get('classTop','-'), scoreGap.get('schoolTop','-'), scoreGap.get('unionTop','-')),
        ("平均分", scoreGap.get('classAvg','-'), scoreGap.get('schoolAvg','-'), scoreGap.get('unionAvg','-'))
    ]
    
    for i, (label, class_val, school_val, union_val) in enumerate(stats_data):
        row_y = data_start_y + i * row_h
        rect_bottom = row_y + row_h - 5
        
        # 标签列（深蓝色背景）
        draw.rectangle([padding+10, row_y, padding+100, rect_bottom], fill=COLOR_PRIMARY)
        draw.text((padding+55, (row_y + rect_bottom)//2), label, fill=COLOR_WHITE, font=font_small, anchor='mm')
        
        # 数值列
        values_text = f"班级: {class_val}    学校: {school_val}    全市: {union_val}"
        bg_color = COLOR_ACCENT_3 if i % 2 == 0 else COLOR_ACCENT_2
        draw.rectangle([padding+100, row_y, width-padding-10, rect_bottom], 
                      fill=bg_color, outline=COLOR_BLACK, width=2)
        draw.text((width//2, (row_y + rect_bottom)//2), values_text, fill=COLOR_BLACK, font=font_small, anchor='mm')
    
    y = stats_start_y + stats_height + 15
    
    # ========== 5. 底部网址条 ==========
    footer_box = [0, y, width, y+footer_height]
    draw.rectangle(footer_box, fill='#95A5A6', outline=COLOR_BLACK, width=border_width)
    footer_text = "成绩查询入口：https://score.submergme.xyz"
    draw.text((width//2, y+22), footer_text, fill=COLOR_WHITE, font=font_small, anchor='mm')
    
    # ========== 7. 保存 ==========
    output_path = os.path.join(temp_dir, f"{examName}.png")
    image.save(output_path, 'PNG', dpi=(300, 300))
    
    return output_path

def generate_xlsx_file(ycj, exam_id, exam_detail_total, temp_dir, examName):
    import openpyxl
    from openpyxl.styles import Font, Border, Side, Alignment
    
    book = openpyxl.Workbook()
    total = book.active
    total.title = '全科'
    
    thin_border = Border(
        left=Side(style='thin'),
        right=Side(style='thin'),
        top=Side(style='thin'),
        bottom=Side(style='thin')
    )
    center_alignment = Alignment(horizontal='center', vertical='center')
    font_normal = Font(name='宋体', size=11)
    font_bold = Font(name='宋体', size=11, bold=True)
    
    def apply_cell_style(cell, bold=False):
        cell.font = font_bold if bold else font_normal
        cell.alignment = center_alignment
        cell.border = thin_border
    
    def apply_sheet_style(sheet, max_row, max_col):
        for row_num in range(1, max_row + 1):
            sheet.row_dimensions[row_num].height = 17.55
        for col_letter in [chr(i) for i in range(ord('A'), ord('A') + max_col)]:
            sheet.column_dimensions[col_letter].width = 13.33
    
    total['A1'] = '成绩单'
    apply_cell_style(total['A1'], bold=True)
    total['A2'] = '科目'
    apply_cell_style(total['A2'], bold=True)
    total['B2'] = '实际成绩'
    apply_cell_style(total['B2'], bold=True)
    total['C2'] = '卷面成绩'
    apply_cell_style(total['C2'], bold=True)
    total['D2'] = '班级排名'
    apply_cell_style(total['D2'], bold=True)
    total['E2'] = '学校排名'
    apply_cell_style(total['E2'], bold=True)
    total['F2'] = '全市排名'
    apply_cell_style(total['F2'], bold=True)
    
    i = 3
    try:
        app.logger.debug(f'generate_xlsx_file - exam_detail_total 结构：{exam_detail_total.keys()}')
        
        if 'stuOrder' not in exam_detail_total:
            app.logger.error(f'exam_detail_total 中没有 stuOrder 键')
            total['A3'] = '数据不可用'
            apply_cell_style(total['A3'], bold=True)
            i += 1
        else:
            stu_order = exam_detail_total['stuOrder']
            app.logger.debug(f'stuOrder 类型：{type(stu_order)}')
            
            if not isinstance(stu_order, dict):
                app.logger.error(f'stuOrder 不是字典，而是 {type(stu_order)}: {stu_order}')
                total['A3'] = '数据格式错误'
                apply_cell_style(total['A3'], bold=True)
                i += 1
            else:
                if 'subjects' not in stu_order:
                    app.logger.error(f'stuOrder 中没有 subjects 键')
                    total['A3'] = '无科目数据'
                    apply_cell_style(total['A3'], bold=True)
                    i += 1
                else:
                    subjects = stu_order['subjects']
                    app.logger.debug(f'subjects 类型：{type(subjects)}, 长度：{len(subjects)}')
                    
                    if not isinstance(subjects, list):
                        app.logger.error(f'subjects 不是列表，而是 {type(subjects)}: {subjects}')
                        total['A3'] = '科目数据格式错误'
                        apply_cell_style(total['A3'], bold=True)
                        i += 1
                    else:
                        for subject in subjects:
                            app.logger.debug(f'处理科目：{subject}')
                            if not isinstance(subject, dict):
                                app.logger.error(f'subject 不是字典，而是 {type(subject)}: {subject}')
                                continue
                            
                            total['A{}'.format(i)] = html.escape(str(subject.get('name', '')))
                            apply_cell_style(total['A{}'.format(i)], bold=True)
                            total['B{}'.format(i)] = '{}/{}'.format(str(html.escape(str(subject.get('score', '')))), str(html.escape(str(subject.get('fullScore', '')))))
                            apply_cell_style(total['B{}'.format(i)])
                            total['C{}'.format(i)] = '{}/{}'.format(str(html.escape(str(subject.get('paperScore', '')))), str(html.escape(str(subject.get('fullScore', '')))))
                            apply_cell_style(total['C{}'.format(i)])
                            total['D{}'.format(i)] = str(html.escape(str(subject.get('classOrder', ''))))
                            apply_cell_style(total['D{}'.format(i)])
                            total['E{}'.format(i)] = str(html.escape(str(subject.get('schoolOrder', ''))))
                            apply_cell_style(total['E{}'.format(i)])
                            total['F{}'.format(i)] = str(html.escape(str(subject.get('unionOrder', ''))))
                            apply_cell_style(total['F{}'.format(i)])
                            i += 1
    except Exception as e:
        app.logger.error(f'处理科目成绩时出错：{str(e)}')
        import traceback
        app.logger.error(traceback.format_exc())
        raise
    
    i += 1
    try:
        if 'stuOrder' not in exam_detail_total:
            app.logger.error(f'exam_detail_total 中没有 stuOrder 键')
            total['A{}'.format(i)] = '分数差距'
            apply_cell_style(total['A{}'.format(i)], bold=True)
            total['A{}'.format(i+1)] = '数据不可用'
            apply_cell_style(total['A{}'.format(i+1)])
            i += 5
        else:
            stu_order = exam_detail_total['stuOrder']
            if not isinstance(stu_order, dict):
                app.logger.error(f'stuOrder 不是字典，而是 {type(stu_order)}: {stu_order}')
                total['A{}'.format(i)] = '分数差距'
                apply_cell_style(total['A{}'.format(i)], bold=True)
                total['A{}'.format(i+1)] = '数据格式错误'
                apply_cell_style(total['A{}'.format(i+1)])
                i += 5
            else:
                if 'scoreGap' not in stu_order:
                    app.logger.error(f'stuOrder 中没有 scoreGap 键')
                    total['A{}'.format(i)] = '分数差距'
                    apply_cell_style(total['A{}'.format(i)], bold=True)
                    total['A{}'.format(i+1)] = '数据不可用'
                    apply_cell_style(total['A{}'.format(i+1)])
                    i += 5
                else:
                    scoreGap = stu_order['scoreGap']
                    app.logger.debug(f'scoreGap 类型：{type(scoreGap)}')
                    
                    if not isinstance(scoreGap, dict):
                        app.logger.error(f'scoreGap 不是字典，而是 {type(scoreGap)}: {scoreGap}')
                        total['A{}'.format(i)] = '分数差距'
                        apply_cell_style(total['A{}'.format(i)], bold=True)
                        total['A{}'.format(i+1)] = '数据格式错误'
                        apply_cell_style(total['A{}'.format(i+1)])
                        i += 5
                    else:
                        total['A{}'.format(i)] = '分数差距'
                        apply_cell_style(total['A{}'.format(i)], bold=True)
                        total['A{}'.format(i+1)] = '数据'
                        apply_cell_style(total['A{}'.format(i+1)], bold=True)
                        total['B{}'.format(i+1)] = '班级'
                        apply_cell_style(total['B{}'.format(i+1)], bold=True)
                        total['C{}'.format(i+1)] = '学校'
                        apply_cell_style(total['C{}'.format(i+1)], bold=True)
                        total['D{}'.format(i+1)] = '全市'
                        apply_cell_style(total['D{}'.format(i+1)], bold=True)
                        total['A{}'.format(i+2)] = '考生数'
                        apply_cell_style(total['A{}'.format(i+2)], bold=True)
                        total['B{}'.format(i+2)] = str(html.escape(str(scoreGap.get('classNum', ''))))
                        apply_cell_style(total['B{}'.format(i+2)])
                        total['C{}'.format(i+2)] = str(html.escape(str(scoreGap.get('schoolNum', ''))))
                        apply_cell_style(total['C{}'.format(i+2)])
                        total['D{}'.format(i+2)] = str(html.escape(str(scoreGap.get('unionNum', ''))))
                        apply_cell_style(total['D{}'.format(i+2)])
                        total['A{}'.format(i+3)] = '最高分'
                        apply_cell_style(total['A{}'.format(i+3)], bold=True)
                        total['B{}'.format(i+3)] = str(html.escape(str(scoreGap.get('classTop', ''))))
                        apply_cell_style(total['B{}'.format(i+3)])
                        total['C{}'.format(i+3)] = str(html.escape(str(scoreGap.get('schoolTop', ''))))
                        apply_cell_style(total['C{}'.format(i+3)])
                        total['D{}'.format(i+3)] = str(html.escape(str(scoreGap.get('unionTop', ''))))
                        apply_cell_style(total['D{}'.format(i+3)])
                        total['A{}'.format(i+4)] = '平均分'
                        apply_cell_style(total['A{}'.format(i+4)], bold=True)
                        total['B{}'.format(i+4)] = str(html.escape(str(scoreGap.get('classAvg', ''))))
                        apply_cell_style(total['B{}'.format(i+4)])
                        total['C{}'.format(i+4)] = str(html.escape(str(scoreGap.get('schoolAvg', ''))))
                        apply_cell_style(total['C{}'.format(i+4)])
                        total['D{}'.format(i+4)] = str(html.escape(str(scoreGap.get('unionAvg', ''))))
                        apply_cell_style(total['D{}'.format(i+4)])
    except Exception as e:
        app.logger.error(f'处理分数差距时出错：{str(e)}')
        import traceback
        app.logger.error(traceback.format_exc())
        raise
    
    subject_list = ycj.get_subject_list(exam_id)
    for subject in subject_list:
        try:
            app.logger.debug(f'处理科目：{subject}')
            
            if not isinstance(subject, dict):
                app.logger.error(f'subject 不是字典，而是 {type(subject)}: {subject}')
                continue
                
            subject_name = html.escape(str(subject.get('name', '未知科目')))
            subject_id = subject.get('id', '')
            
            if not subject_id:
                app.logger.error(f'科目没有 id: {subject}')
                continue
                
            sheet = book.create_sheet(subject_name)
            
            subject_data = ycj.get_exam_detail_subject(exam_id, subject_id)
            app.logger.debug(f'subject_data 类型：{type(subject_data)}')
            
            if not isinstance(subject_data, dict):
                app.logger.error(f'subject_data 不是字典，而是 {type(subject_data)}: {subject_data}')
                sheet['A1'] = '数据格式错误'
                apply_cell_style(sheet['A1'], bold=True)
                continue
            
            questions_data = ycj.get_exam_detail_subject_questions(exam_id, subject_id)
            app.logger.debug(f'questions_data 类型：{type(questions_data)}')
            
            sheet['A1'] = '分数差距'
            apply_cell_style(sheet['A1'], bold=True)
            if 'stuOrder' not in subject_data:
                app.logger.error(f'subject_data 中没有 stuOrder 键')
                sheet['A2'] = '数据不可用'
                apply_cell_style(sheet['A2'])
            else:
                stu_order = subject_data['stuOrder']
                if not isinstance(stu_order, dict):
                    app.logger.error(f'stuOrder 不是字典，而是 {type(stu_order)}: {stu_order}')
                    sheet['A2'] = '数据格式错误'
                    apply_cell_style(sheet['A2'])
                else:
                    if 'scoreGap' not in stu_order:
                        app.logger.error(f'stuOrder 中没有 scoreGap 键')
                        sheet['A2'] = '数据不可用'
                        apply_cell_style(sheet['A2'])
                    else:
                        scoreGap = stu_order['scoreGap']
                        if not isinstance(scoreGap, dict):
                            app.logger.error(f'scoreGap 不是字典，而是 {type(scoreGap)}: {scoreGap}')
                            sheet['A2'] = '数据格式错误'
                            apply_cell_style(sheet['A2'])
                        else:
                            sheet['A2'] = '数据'
                            apply_cell_style(sheet['A2'], bold=True)
                            sheet['B2'] = '班级'
                            apply_cell_style(sheet['B2'], bold=True)
                            sheet['C2'] = '学校'
                            apply_cell_style(sheet['C2'], bold=True)
                            sheet['D2'] = '全市'
                            apply_cell_style(sheet['D2'], bold=True)
                            sheet['A3'] = '考生数'
                            apply_cell_style(sheet['A3'], bold=True)
                            sheet['B3'] = str(html.escape(str(scoreGap.get('classNum', ''))))
                            apply_cell_style(sheet['B3'])
                            sheet['C3'] = str(html.escape(str(scoreGap.get('schoolNum', ''))))
                            apply_cell_style(sheet['C3'])
                            sheet['D3'] = str(html.escape(str(scoreGap.get('unionNum', ''))))
                            apply_cell_style(sheet['D3'])
                            sheet['A4'] = '最高分'
                            apply_cell_style(sheet['A4'], bold=True)
                            sheet['B4'] = str(html.escape(str(scoreGap.get('classTop', ''))))
                            apply_cell_style(sheet['B4'])
                            sheet['C4'] = str(html.escape(str(scoreGap.get('schoolTop', ''))))
                            apply_cell_style(sheet['C4'])
                            sheet['D4'] = str(html.escape(str(scoreGap.get('unionTop', ''))))
                            apply_cell_style(sheet['D4'])
                            sheet['A5'] = '平均分'
                            apply_cell_style(sheet['A5'], bold=True)
                            sheet['B5'] = str(html.escape(str(scoreGap.get('classAvg', ''))))
                            apply_cell_style(sheet['B5'])
                            sheet['C5'] = str(html.escape(str(scoreGap.get('schoolAvg', ''))))
                            apply_cell_style(sheet['C5'])
                            sheet['D5'] = str(html.escape(str(scoreGap.get('unionAvg', ''))))
                            apply_cell_style(sheet['D5'])
            
            sheet['A7'] = '难度失分分析'
            apply_cell_style(sheet['A7'], bold=True)
            sheet['A8'] = '数据'
            apply_cell_style(sheet['A8'], bold=True)
            sheet['B8'] = '简单题'
            apply_cell_style(sheet['B8'], bold=True)
            sheet['C8'] = '中等题'
            apply_cell_style(sheet['C8'], bold=True)
            sheet['D8'] = '难题'
            apply_cell_style(sheet['D8'], bold=True)
            sheet['A9'] = '题量'
            apply_cell_style(sheet['A9'], bold=True)
            sheet['B9'] = str(html.escape(str(subject_data.get('loseScoreCount1', ''))))
            apply_cell_style(sheet['B9'])
            sheet['C9'] = str(html.escape(str(subject_data.get('loseScoreCount2', ''))))
            apply_cell_style(sheet['C9'])
            sheet['D9'] = str(html.escape(str(subject_data.get('loseScoreCount3', ''))))
            apply_cell_style(sheet['D9'])
            sheet['A10'] = '分值'
            apply_cell_style(sheet['A10'], bold=True)
            sheet['B10'] = str(html.escape(str(subject_data.get('loseTotalScore1', ''))))
            apply_cell_style(sheet['B10'])
            sheet['C10'] = str(html.escape(str(subject_data.get('loseTotalScore2', ''))))
            apply_cell_style(sheet['C10'])
            sheet['D10'] = str(html.escape(str(subject_data.get('loseTotalScore3', ''))))
            apply_cell_style(sheet['D10'])
            sheet['A11'] = '丢分'
            apply_cell_style(sheet['A11'], bold=True)
            sheet['B11'] = str(html.escape(str(subject_data.get('loseScore1', ''))))
            apply_cell_style(sheet['B11'])
            sheet['C11'] = str(html.escape(str(subject_data.get('loseScore2', ''))))
            apply_cell_style(sheet['C11'])
            sheet['D11'] = str(html.escape(str(subject_data.get('loseScore3', ''))))
            apply_cell_style(sheet['D11'])
            sheet['A12'] = '得分率'
            apply_cell_style(sheet['A12'], bold=True)
            sheet['B12'] = str(html.escape(str(subject_data.get('loseTotalRateScore1', ''))))
            apply_cell_style(sheet['B12'])
            sheet['C12'] = str(html.escape(str(subject_data.get('loseTotalRateScore2', ''))))
            apply_cell_style(sheet['C12'])
            sheet['D12'] = str(html.escape(str(subject_data.get('loseTotalRateScore3', ''))))
            apply_cell_style(sheet['D12'])
            
            sheet['A14'] = '小分情况'
            apply_cell_style(sheet['A14'], bold=True)
            sheet['A15'] = '题目'
            apply_cell_style(sheet['A15'], bold=True)
            sheet['B15'] = '得分'
            apply_cell_style(sheet['B15'], bold=True)
            sheet['C15'] = '我的得分率'
            apply_cell_style(sheet['C15'], bold=True)
            sheet['D15'] = '班得分率'
            apply_cell_style(sheet['D15'], bold=True)
            sheet['E15'] = '校得分率'
            apply_cell_style(sheet['E15'], bold=True)
            sheet['F15'] = '市得分率'
            apply_cell_style(sheet['F15'], bold=True)
            
            max_row = 15
            if 'questRates' in subject_data:
                quest_rates = subject_data['questRates']
                if isinstance(quest_rates, list):
                    row_idx = 16
                    for j in range(len(quest_rates)):
                        quest_rate = quest_rates[j]
                        
                        if not isinstance(quest_rate, dict):
                            app.logger.error(f'questRates[{j}] 不是字典，而是 {type(quest_rate)}: {quest_rate}')
                            continue
                            
                        question = {}
                        if isinstance(questions_data, list) and j < len(questions_data):
                            question = questions_data[j]
                            if not isinstance(question, dict):
                                app.logger.error(f'questions[{j}] 不是字典，而是 {type(question)}: {question}')
                                question = {}
                        
                        sheet['A{}'.format(row_idx)] = html.escape(str(quest_rate.get('title', '')))
                        apply_cell_style(sheet['A{}'.format(row_idx)], bold=True)
                        sheet['B{}'.format(row_idx)] = '{}/{}'.format(str(html.escape(str(question.get('score', '')))), str(html.escape(str(question.get('totalScore', '')))))
                        apply_cell_style(sheet['B{}'.format(row_idx)])
                        sheet['C{}'.format(row_idx)] = str(html.escape(str(quest_rate.get('scoreRate', ''))))
                        apply_cell_style(sheet['C{}'.format(row_idx)])
                        sheet['D{}'.format(row_idx)] = str(html.escape(str(quest_rate.get('classScoreRate', ''))))
                        apply_cell_style(sheet['D{}'.format(row_idx)])
                        sheet['E{}'.format(row_idx)] = str(html.escape(str(quest_rate.get('schoolScoreRate', ''))))
                        apply_cell_style(sheet['E{}'.format(row_idx)])
                        sheet['F{}'.format(row_idx)] = str(html.escape(str(quest_rate.get('unionScoreRate', ''))))
                        apply_cell_style(sheet['F{}'.format(row_idx)])
                        row_idx += 1
                        max_row = row_idx - 1
                else:
                    app.logger.error(f'questRates 不是列表，而是 {type(quest_rates)}: {quest_rates}')
            else:
                app.logger.error(f'subject_data 中没有 questRates 键')
            
            apply_sheet_style(sheet, max_row, 6)
        except Exception as e:
            app.logger.error(f'处理单科 {subject_name} 时出错：{str(e)}')
            import traceback
            app.logger.error(traceback.format_exc())
            raise
    
    apply_sheet_style(total, i + 5, 6)
    output_path = os.path.join(temp_dir, f"{examName}.xlsx")
    book.save(output_path)
    
    return output_path

@app.route('/api/logout', methods=['POST'])
@csrf_required
def logout():
    session_id = request.headers.get('X-Session-ID')
    
    if session_id and session_id in sessions:
        # 检查是否存在 'ycj' 键，避免 KeyError
        if 'ycj' in sessions[session_id]:
            ycj = sessions[session_id]['ycj']
            ycj.logout()
        del sessions[session_id]
        app.logger.info(f'用户登出：{session_id}')
    
    return jsonify({'message': '登出成功'})

@app.route('/api/batch-exams', methods=['POST'])
@csrf_required
def batch_check_exams():
    session_id = request.headers.get('X-Session-ID')
    
    if not session_id or session_id not in sessions:
        return jsonify({'error': '未登录或会话已过期'}), 401
    
    data = request.json
    exam_ids = data.get('exam_ids', [])
    
    if not exam_ids:
        return jsonify({'error': '请提供考试 ID 列表'}), 400
    
    ycj = sessions[session_id]['ycj']
    valid_exams = []
    
    for exam_id in exam_ids:
        try:
            exam_id_int = int(exam_id)
            exam_detail = ycj.get_exam_detail_total(exam_id_int)
            exam_name = html.escape(str(exam_detail.get('examName', '')))
            
            if exam_name:
                valid_exams.append({
                    'exam_id': exam_id,
                    'exam_name': exam_name
                })
        except Exception as e:
            app.logger.error(f'检查考试 ID {exam_id} 时出错：{str(e)}')
    
    app.logger.info(f'批量查询考试 ID 完成，找到 {len(valid_exams)} 个有效考试')
    return jsonify({'exams': valid_exams})

@app.route('/api/batch-exams-multithread', methods=['POST'])
@csrf_required
def batch_check_exams_multithread():
    """多线程批量查询考试 ID（支持管理员和普通用户）"""
    session_id = request.headers.get('X-Session-ID')
    
    if not session_id or session_id not in sessions:
        return jsonify({'error': '未登录或会话已过期'}), 401
    
    # 检查是否是管理员或者是普通用户（普通用户也可以查询）
    is_admin = sessions[session_id].get('is_admin', False)
    
    data = request.json
    exam_ids = data.get('exam_ids', [])
    
    if not exam_ids:
        return jsonify({'error': '请提供考试 ID 列表'}), 400
    
    # 使用当前 session 的 ycj 对象进行查询
    # 如果是管理员，需要创建临时的 ycj 对象（因为管理员 session 没有 ycj）
    # 如果是普通用户，直接使用 session 中的 ycj 对象
    if is_admin:
        # 管理员没有 ycj 对象，需要创建一个临时的
        # 使用一个新的 session ID 来查询，避免与管理员 session 冲突
        import uuid
        query_session_id = str(uuid.uuid4())
        ycj = api.YunchengjiAPI(query_session_id)
        app.logger.debug('管理员批量查询：创建临时 ycj 对象')
    else:
        # 普通用户，直接使用 session 中的 ycj 对象
        ycj = sessions[session_id].get('ycj')
        if not ycj:
            return jsonify({'error': '会话异常，请重新登录'}), 400
        app.logger.debug(f'普通用户批量查询：使用现有 ycj 对象，session_id={session_id}')
    
    valid_exams = []
    
    # 使用多线程查询
    from concurrent.futures import ThreadPoolExecutor, as_completed
    
    def check_single_exam(exam_id):
        """查询单个考试"""
        try:
            exam_id_int = int(exam_id)
            exam_detail = ycj.get_exam_detail_total(exam_id_int)
            exam_name = html.escape(str(exam_detail.get('examName', '')))
            
            if exam_name:
                return {'exam_id': exam_id, 'exam_name': exam_name}
        except Exception as e:
            app.logger.debug(f'查询考试 ID {exam_id} 失败：{str(e)}')
        return None
    
    # 使用线程池并行查询（最多 10 个并发线程）
    max_workers = min(10, len(exam_ids))
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        # 提交所有任务
        future_to_exam = {executor.submit(check_single_exam, exam_id): exam_id for exam_id in exam_ids}
        
        # 收集结果
        for future in as_completed(future_to_exam):
            result = future.result()
            if result:
                valid_exams.append(result)
    
    app.logger.info(f'批量查询考试 ID 完成，提交 {len(exam_ids)} 个，找到 {len(valid_exams)} 个有效考试')
    return jsonify({'exams': valid_exams})

@app.route('/api/validate-code', methods=['POST'])
@csrf_required
def validate_code():
    session_id = request.headers.get('X-Session-ID')
    
    if not session_id or session_id not in sessions:
        return jsonify({'error': '未登录或会话已过期'}), 401
    
    is_banned, remaining = check_code_ip_ban()
    if is_banned:
        return jsonify({'error': f'由于多次验证失败，您的IP已被锁定，请 {remaining} 分钟后再试'}), 429
    
    username = sessions[session_id]['username']
    data = request.json
    code = data.get('code', '').strip()
    
    if not code:
        return jsonify({'error': '请输入兑换码'}), 400
    
    try:
        global cached_codes
        cached_codes = None  # 清除缓存，强制重新加载
        codes = load_codes()
        
        code_info = None
        for i, info in enumerate(codes):
            if info['code'] == code and info['status'] == 'active':
                code_info = info
                code_index = i
                break
        
        if code_info:
            clear_code_failure()
            current_time = datetime.datetime.now()
            has_permission, existing_expiry = check_user_permission(username)
            if has_permission and existing_expiry:
                expiry_time = existing_expiry + datetime.timedelta(hours=1)
            else:
                expiry_time = current_time + datetime.timedelta(hours=1)
            user_permissions[username] = expiry_time
            save_user_permissions()
            
            codes[code_index]['status'] = 'inactive'
            save_codes(codes)
            
            usage_log = {
                'code': code,
                'username': username,
                'used_at': datetime.datetime.now().isoformat()
            }
            code_usage_logs.append(usage_log)
            save_code_usage_logs()
            
            app.logger.info(f'用户 {username} 兑换码验证成功，权限激活至 {expiry_time}')
            return jsonify({
                'success': True,
                'message': '兑换码验证成功，权限已激活',
                'permission': {
                    'has_permission': True,
                    'expiry_time': expiry_time.isoformat()
                }
            })
        else:
            is_banned = record_code_failure()
            client_ip = request.remote_addr
            remaining_attempts = 10 - code_attempts.get(client_ip, 0)
            if is_banned:
                return jsonify({'error': '兑换码无效或已使用。由于连续输错10次，您的IP已被锁定10分钟'}), 429
            return jsonify({'error': f'兑换码无效或已使用，剩余尝试次数：{remaining_attempts}'}), 400
    except Exception as e:
        app.logger.error(f'验证兑换码时出错：{str(e)}')
        return jsonify({'error': '验证兑换码时出错'}), 500

@app.route('/api/check-permission', methods=['GET'])
def check_permission():
    session_id = request.headers.get('X-Session-ID')
    
    if not session_id or session_id not in sessions:
        return jsonify({'error': '未登录或会话已过期'}), 401
    
    username = sessions[session_id]['username']
    has_permission, expiry_time = check_user_permission(username)
    permission_info = {
        'has_permission': has_permission,
        'expiry_time': expiry_time.isoformat() if expiry_time else None
    }
    
    return jsonify({'permission': permission_info})

@app.route('/api/admin/users', methods=['GET'])
def get_all_users():
    """管理员获取所有用户信息（密码可解密查看）"""
    session_id = request.headers.get('X-Session-ID')
    
    if not session_id or session_id not in sessions:
        return jsonify({'error': '未授权访问'}), 403
    
    if not sessions[session_id].get('is_admin'):
        return jsonify({'error': '未授权访问'}), 403
    
    user_data_file = 'data/user_info.json'
    user_data = []
    if os.path.exists(user_data_file):
        try:
            with open(user_data_file, 'r', encoding='utf-8') as f:
                user_data = json.load(f)
        except Exception as e:
            app.logger.error(f'读取用户数据文件失败：{str(e)}')
    
    for user in user_data:
        has_permission, expiry_time = check_user_permission(user['username'])
        user['has_permission'] = has_permission
        
        # 检查是否为永久权限
        is_permanent = False
        if expiry_time and expiry_time.year >= 9999:
            is_permanent = True
            user['expiry_time'] = 'permanent'
            user['is_permanent'] = True
        else:
            user['expiry_time'] = expiry_time.isoformat() if expiry_time else None
            user['is_permanent'] = False
        
        # 解密密码供管理员查看
        try:
            decrypted = crypto_manager.decrypt(user.get('password', ''))
            user['password_plain'] = decrypted if decrypted else user.get('password', '')
        except Exception as e:
            app.logger.error(f'解密密码失败：{str(e)}')
            user['password_plain'] = user.get('password', '')
    
    return jsonify({'users': user_data})

@app.route('/api/admin/logs', methods=['GET'])
def get_logs():
    """管理员获取日志"""
    session_id = request.headers.get('X-Session-ID')
    
    if not session_id or session_id not in sessions or not sessions[session_id].get('is_admin'):
        return jsonify({'error': '未授权访问'}), 403
    
    logs = {}
    log_dir = 'logs'
    if os.path.exists(log_dir):
        for log_file in os.listdir(log_dir):
            if log_file.endswith('.log'):
                log_path = os.path.join(log_dir, log_file)
                try:
                    with open(log_path, 'r', encoding='utf-8', errors='ignore') as f:
                        logs[log_file] = f.readlines()[-500:]
                except Exception as e:
                    app.logger.error(f'读取日志文件 {log_file} 失败：{str(e)}')
                    logs[log_file] = [f'读取失败：{str(e)}']
    
    return jsonify({'logs': logs})

@app.route('/api/admin/permission', methods=['POST'])
@csrf_required
def update_user_permission():
    """管理员修改用户权限（支持多种模式）"""
    session_id = request.headers.get('X-Session-ID')
    
    if not session_id or session_id not in sessions or not sessions[session_id].get('is_admin'):
        return jsonify({'error': '未授权访问'}), 403
    
    data = request.json
    username = data.get('username')
    action = data.get('action')
    hours = data.get('hours', 1)
    expiry_date = data.get('expiry_date')  # 指定到期日期
    permanent = data.get('permanent', False)  # 是否永久权限
    
    if not username:
        return jsonify({'error': '请提供用户名'}), 400
    
    if action == 'activate':
        current_time = datetime.datetime.now()
        
        # 永久权限模式
        if permanent:
            # 设置为 9999 年，表示永久
            expiry_time = datetime.datetime(9999, 12, 31, 23, 59, 59)
            user_permissions[username] = expiry_time
            save_user_permissions()
            app.logger.info(f'管理员为用户 {username} 设置永久权限')
            return jsonify({
                'success': True, 
                'message': f'用户 {username} 已获得永久权限',
                'permanent': True
            })
        
        # 指定日期模式
        elif expiry_date:
            try:
                expiry_time = datetime.datetime.fromisoformat(expiry_date)
                user_permissions[username] = expiry_time
                save_user_permissions()
                app.logger.info(f'管理员为用户 {username} 设置权限至 {expiry_time}')
                return jsonify({
                    'success': True, 
                    'message': f'用户 {username} 权限已设置至 {expiry_time.strftime("%Y-%m-%d %H:%M")}',
                    'expiry_time': expiry_time.isoformat()
                })
            except ValueError as e:
                return jsonify({'error': '无效的日期格式'}), 400
        
        # 小时数模式（原有功能）
        else:
            has_permission, existing_expiry = check_user_permission(username)
            if has_permission and existing_expiry:
                expiry_time = existing_expiry + datetime.timedelta(hours=hours)
            else:
                expiry_time = current_time + datetime.timedelta(hours=hours)
            user_permissions[username] = expiry_time
            save_user_permissions()
            app.logger.info(f'管理员激活用户 {username} 的权限，时长 {hours} 小时')
            return jsonify({
                'success': True, 
                'message': f'用户 {username} 权限已激活 {hours} 小时',
                'expiry_time': expiry_time.isoformat()
            })
    
    elif action == 'deactivate':
        if username in user_permissions:
            del user_permissions[username]
            save_user_permissions()
            app.logger.info(f'管理员禁用用户 {username} 的权限')
            return jsonify({'success': True, 'message': f'用户 {username} 权限已禁用'})
        else:
            return jsonify({'success': True, 'message': f'用户 {username} 无权限记录'})
    else:
        return jsonify({'error': '无效的操作'}), 400

@app.route('/api/admin/current', methods=['GET'])
def get_current_admin():
    """获取当前管理员信息"""
    session_id = request.headers.get('X-Session-ID')
    
    if not session_id or session_id not in sessions or not sessions[session_id].get('is_admin'):
        return jsonify({'error': '未授权访问'}), 403
    
    return jsonify({'is_admin': True, 'username': sessions[session_id]['username']})

@app.route('/api/admin/codes', methods=['GET'])
def get_codes():
    """管理员获取兑换码列表"""
    session_id = request.headers.get('X-Session-ID')
    
    if not session_id or session_id not in sessions or not sessions[session_id].get('is_admin'):
        return jsonify({'error': '未授权访问'}), 403
    
    codes = load_codes()
    return jsonify({'codes': codes})

@app.route('/api/admin/codes', methods=['POST'])
@csrf_required
def add_code():
    """管理员新增兑换码（支持单个和批量）"""
    session_id = request.headers.get('X-Session-ID')
    
    if not session_id or session_id not in sessions or not sessions[session_id].get('is_admin'):
        return jsonify({'error': '未授权访问'}), 403
    
    data = request.json
    code = data.get('code', '').strip()
    codes_input = data.get('codes', '').strip()  # 批量导入的兑换码
    
    try:
        global cached_codes
        cached_codes = None  # 清除缓存，强制重新加载
        codes = load_codes()
        added_count = 0
        
        # 批量导入模式
        if codes_input:
            code_lines = [line.strip() for line in codes_input.split('\n') if line.strip()]
            for code_line in code_lines:
                # 检查是否已存在
                exists = any(c['code'] == code_line for c in codes)
                if not exists:
                    codes.append({'code': code_line, 'status': 'active'})
                    added_count += 1
                    app.logger.info(f'管理员批量新增兑换码：{code_line}')
            
            save_codes(codes)
            return jsonify({
                'success': True, 
                'message': f'成功添加 {added_count} 个兑换码',
                'added_count': added_count
            })
        
        # 单个添加模式
        elif code:
            # 检查是否已存在
            for existing_code in codes:
                if existing_code['code'] == code:
                    return jsonify({'error': '兑换码已存在'}), 400
            
            codes.append({'code': code, 'status': 'active'})
            save_codes(codes)
            
            app.logger.info(f'管理员新增兑换码：{code}')
            return jsonify({'success': True, 'message': '兑换码添加成功'})
        else:
            return jsonify({'error': '请输入兑换码'}), 400
            
    except Exception as e:
        app.logger.error(f'添加兑换码时出错：{str(e)}')
        return jsonify({'error': '添加兑换码时出错'}), 500

@app.route('/api/admin/codes/<code>', methods=['PUT'])
def update_code_status(code):
    """管理员修改兑换码状态"""
    session_id = request.headers.get('X-Session-ID')
    
    if not session_id or session_id not in sessions or not sessions[session_id].get('is_admin'):
        return jsonify({'error': '未授权访问'}), 403
    
    data = request.json
    status = data.get('status')
    
    if status not in ['active', 'inactive']:
        return jsonify({'error': '无效的状态'}), 400
    
    try:
        global cached_codes
        cached_codes = None  # 清除缓存，强制重新加载
        codes = load_codes()
        code_found = False
        for i, code_info in enumerate(codes):
            if code_info['code'] == code:
                codes[i]['status'] = status
                code_found = True
                break
        
        if code_found:
            save_codes(codes)
            app.logger.info(f'管理员更新兑换码 {code} 状态为 {status}')
            return jsonify({'success': True, 'message': '兑换码状态更新成功'})
        else:
            return jsonify({'error': '兑换码不存在'}), 404
    except Exception as e:
        app.logger.error(f'更新兑换码状态时出错：{str(e)}')
        return jsonify({'error': '更新兑换码状态时出错'}), 500

@app.route('/api/admin/code-logs', methods=['GET'])
def get_code_usage_logs():
    """管理员获取兑换码使用记录"""
    session_id = request.headers.get('X-Session-ID')
    
    if not session_id or session_id not in sessions or not sessions[session_id].get('is_admin'):
        return jsonify({'error': '未授权访问'}), 403
    
    return jsonify({'logs': code_usage_logs})

@app.route('/api/admin/logs/level', methods=['PUT'])
def update_log_level():
    """管理员切换日志记录级别"""
    session_id = request.headers.get('X-Session-ID')
    
    if not session_id or session_id not in sessions or not sessions[session_id].get('is_admin'):
        return jsonify({'error': '未授权访问'}), 403
    
    data = request.json
    level = data.get('level')
    
    if level not in ['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL']:
        return jsonify({'error': '无效的日志级别'}), 400
    
    try:
        app.logger.setLevel(getattr(logging, level))
        for handler in app.logger.handlers:
            handler.setLevel(getattr(logging, level))
        
        app.logger.info(f'管理员将日志级别更新为 {level}')
        return jsonify({'success': True, 'message': f'日志级别已更新为 {level}'})
    except Exception as e:
        app.logger.error(f'更新日志级别时出错：{str(e)}')
        return jsonify({'error': '更新日志级别时出错'}), 500

@app.route('/api/admin/logs/clear', methods=['POST'])
@csrf_required
def clear_logs():
    """管理员清除日志"""
    session_id = request.headers.get('X-Session-ID')
    
    if not session_id or session_id not in sessions or not sessions[session_id].get('is_admin'):
        return jsonify({'error': '未授权访问'}), 403
    
    data = request.json
    action = data.get('action', 'all')
    
    try:
        log_dir = 'logs'
        if os.path.exists(log_dir):
            for log_file in os.listdir(log_dir):
                if log_file.endswith('.log'):
                    log_path = os.path.join(log_dir, log_file)
                    if action == 'all':
                        with open(log_path, 'w', encoding='utf-8') as f:
                            f.write('')
                    elif action == '7days':
                        pass
        
        app.logger.info(f'管理员执行日志清除操作：{action}')
        return jsonify({'success': True, 'message': '日志清除成功'})
    except Exception as e:
        app.logger.error(f'清除日志时出错：{str(e)}')
        return jsonify({'error': '清除日志时出错'}), 500

@app.route('/api/admin/dashboard', methods=['GET'])
def get_dashboard_data():
    """管理员获取仪表盘数据"""
    session_id = request.headers.get('X-Session-ID')
    
    if not session_id or session_id not in sessions or not sessions[session_id].get('is_admin'):
        return jsonify({'error': '未授权访问'}), 403
    
    try:
        user_data_file = 'data/user_info.json'
        total_users = 0
        today_new_users = 0
        if os.path.exists(user_data_file):
            with open(user_data_file, 'r', encoding='utf-8') as f:
                user_data = json.load(f)
                total_users = len(user_data)
                today = datetime.datetime.now().date()
                for user in user_data:
                    first_login = datetime.datetime.fromisoformat(user['first_login'].replace('Z', '+00:00')).date()
                    if first_login == today:
                        today_new_users += 1
        
        total_code_uses = len(code_usage_logs)
        
        # 从持久化文件中读取查询次数
        query_count_file = 'data/query_count.json'
        query_count = 0
        if os.path.exists(query_count_file):
            try:
                with open(query_count_file, 'r', encoding='utf-8') as f:
                    content = f.read().strip()
                    if content:  # 文件不为空
                        data = json.loads(content)
                        query_count = data.get('count', 0)
            except (json.JSONDecodeError, KeyError) as e:
                app.logger.warning(f'查询次数文件格式错误，使用默认值 0: {str(e)}')
                query_count = 0
        
        dashboard_data = {
            'total_users': total_users,
            'today_new_users': today_new_users,
            'query_count': query_count,
            'total_code_uses': total_code_uses
        }
        
        return jsonify(dashboard_data)
    except Exception as e:
        app.logger.error(f'获取仪表盘数据时出错：{str(e)}')
        return jsonify({'error': '获取仪表盘数据时出错'}), 500

@app.route('/api/admin/credentials', methods=['PUT'])
def update_admin_credentials():
    """管理员修改账号密码（加密存储）"""
    session_id = request.headers.get('X-Session-ID')
    
    if not session_id or session_id not in sessions or not sessions[session_id].get('is_admin'):
        return jsonify({'error': '未授权访问'}), 403
    
    data = request.json
    new_username = data.get('username')
    new_password = data.get('password')
    
    if not new_username or not new_password:
        return jsonify({'error': '请输入新的用户名和密码'}), 400
    
    try:
        global admin_username, admin_password
        admin_username = new_username
        admin_password = new_password
        
        save_admin_credentials(new_username, new_password)
        
        app.logger.info(f'管理员更新了账号密码，新用户名为：{new_username}')
        return jsonify({'success': True, 'message': '账号密码更新成功'})
    except Exception as e:
        app.logger.error(f'更新管理员账号密码时出错：{str(e)}')
        return jsonify({'error': '更新账号密码时出错'}), 500

@app.route('/api/admin/bind-ycj', methods=['POST'])
@csrf_required
def bind_ycj_account():
    """管理员绑定云成绩账号"""
    session_id = request.headers.get('X-Session-ID')
    
    if not session_id or session_id not in sessions or not sessions[session_id].get('is_admin'):
        return jsonify({'error': '未授权访问'}), 403
    
    data = request.json
    ycj_username = data.get('ycj_username', '').strip()
    ycj_password = data.get('ycj_password', '').strip()
    
    if not ycj_username or not ycj_password:
        return jsonify({'error': '请输入云成绩账号和密码'}), 400
    
    try:
        # 加载现有绑定
        bindings = load_admin_ycj_bindings()
        
        # 加密云成绩密码
        encrypted_password = crypto_manager.encrypt(ycj_password)
        
        # 保存绑定
        bindings[ycj_username] = {
            'username': ycj_username,
            'password': encrypted_password,
            'bound_at': datetime.datetime.now().isoformat()
        }
        
        if save_admin_ycj_bindings(bindings):
            app.logger.info(f'管理员绑定了云成绩账号：{ycj_username}')
            return jsonify({
                'success': True, 
                'message': '云成绩账号绑定成功',
                'ycj_username': ycj_username
            })
        else:
            return jsonify({'error': '保存绑定失败'}), 500
    except Exception as e:
        app.logger.error(f'绑定云成绩账号时出错：{str(e)}')
        return jsonify({'error': '绑定云成绩账号时出错'}), 500

@app.route('/api/admin/unbind-ycj', methods=['POST'])
@csrf_required
def unbind_ycj_account():
    """管理员解绑云成绩账号"""
    session_id = request.headers.get('X-Session-ID')
    
    if not session_id or session_id not in sessions or not sessions[session_id].get('is_admin'):
        return jsonify({'error': '未授权访问'}), 403
    
    data = request.json
    ycj_username = data.get('ycj_username', '').strip()
    
    if not ycj_username:
        return jsonify({'error': '请提供云成绩账号'}), 400
    
    try:
        bindings = load_admin_ycj_bindings()
        
        if ycj_username in bindings:
            del bindings[ycj_username]
            save_admin_ycj_bindings(bindings)
            app.logger.info(f'管理员解绑了云成绩账号：{ycj_username}')
            return jsonify({'success': True, 'message': '云成绩账号已解绑'})
        else:
            return jsonify({'error': '未找到该云成绩账号绑定'}), 404
    except Exception as e:
        app.logger.error(f'解绑云成绩账号时出错：{str(e)}')
        return jsonify({'error': '解绑云成绩账号时出错'}), 500

@app.route('/api/admin/ycj-bindings', methods=['GET'])
def get_ycj_bindings():
    """管理员获取已绑定的云成绩账号列表"""
    session_id = request.headers.get('X-Session-ID')
    
    if not session_id or session_id not in sessions or not sessions[session_id].get('is_admin'):
        return jsonify({'error': '未授权访问'}), 403
    
    try:
        bindings = load_admin_ycj_bindings()
        
        # 返回不包含密码的绑定信息
        binding_list = []
        for username, info in bindings.items():
            binding_list.append({
                'username': username,
                'bound_at': info.get('bound_at', '')
            })
        
        return jsonify({'bindings': binding_list})
    except Exception as e:
        app.logger.error(f'获取云成绩绑定列表时出错：{str(e)}')
        return jsonify({'error': '获取云成绩绑定列表时出错'}), 500

# 考试 ID 公示管理 API
@app.route('/api/exam-ids', methods=['GET'])
def get_exam_ids():
    """获取考试 ID 公示列表（公开接口，无需登录）"""
    try:
        exam_ids = load_exam_ids()
        return jsonify({'exam_ids': exam_ids})
    except Exception as e:
        app.logger.error(f'获取考试 ID 列表时出错：{str(e)}')
        return jsonify({'error': '获取考试 ID 列表时出错'}), 500

@app.route('/api/admin/exam-ids', methods=['GET'])
def admin_get_exam_ids():
    """管理员获取考试 ID 公示列表"""
    session_id = request.headers.get('X-Session-ID')
    
    if not session_id or session_id not in sessions or not sessions[session_id].get('is_admin'):
        return jsonify({'error': '未授权访问'}), 403
    
    try:
        exam_ids = load_exam_ids()
        return jsonify({'exam_ids': exam_ids})
    except Exception as e:
        app.logger.error(f'获取考试 ID 列表时出错：{str(e)}')
        return jsonify({'error': '获取考试 ID 列表时出错'}), 500

@app.route('/api/admin/exam-ids', methods=['POST'])
@csrf_required
def admin_save_exam_ids():
    """管理员保存考试 ID 公示列表"""
    session_id = request.headers.get('X-Session-ID')
    
    if not session_id or session_id not in sessions or not sessions[session_id].get('is_admin'):
        return jsonify({'error': '未授权访问'}), 403
    
    try:
        data = request.json
        exam_ids = data.get('exam_ids', [])
        
        # 验证数据格式
        for exam in exam_ids:
            if not exam.get('id') or not exam.get('name'):
                return jsonify({'error': '考试 ID 和名称不能为空'}), 400
        
        if save_exam_ids(exam_ids):
            app.logger.info(f'管理员保存考试 ID 列表成功，共{len(exam_ids)}条')
            return jsonify({'message': '保存成功'})
        else:
            return jsonify({'error': '保存失败'}), 500
    except Exception as e:
        app.logger.error(f'保存考试 ID 列表时出错：{str(e)}')
        return jsonify({'error': '保存考试 ID 列表时出错'}), 500

@app.route('/api/admin/exam-ids/add', methods=['POST'])
@csrf_required
def admin_add_exam_id():
    """管理员添加单个考试 ID"""
    session_id = request.headers.get('X-Session-ID')
    
    if not session_id or session_id not in sessions or not sessions[session_id].get('is_admin'):
        return jsonify({'error': '未授权访问'}), 403
    
    try:
        data = request.json
        exam_id = data.get('id', '').strip()
        exam_name = data.get('name', '').strip()
        
        if not exam_id or not exam_name:
            return jsonify({'error': '考试 ID 和名称不能为空'}), 400
        
        exam_ids = load_exam_ids()
        
        if any(exam['id'] == exam_id for exam in exam_ids):
            return jsonify({'error': '该考试 ID 已存在'}), 400
        
        exam_ids.append({'id': exam_id, 'name': exam_name})
        
        if save_exam_ids(exam_ids):
            app.logger.info(f'管理员添加考试 ID 成功：{exam_id}')
            return jsonify({'message': '添加成功', 'exam_ids': exam_ids})
        else:
            return jsonify({'error': '保存失败'}), 500
    except Exception as e:
        app.logger.error(f'添加考试 ID 时出错：{str(e)}')
        return jsonify({'error': '添加考试 ID 时出错'}), 500

@app.route('/api/admin/exam-ids/delete', methods=['POST'])
@csrf_required
def admin_delete_exam_id():
    """管理员删除单个考试 ID"""
    session_id = request.headers.get('X-Session-ID')
    
    if not session_id or session_id not in sessions or not sessions[session_id].get('is_admin'):
        return jsonify({'error': '未授权访问'}), 403
    
    try:
        data = request.json
        exam_id = data.get('id', '').strip()
        
        if not exam_id:
            return jsonify({'error': '考试 ID 不能为空'}), 400
        
        exam_ids = load_exam_ids()
        new_list = [exam for exam in exam_ids if exam['id'] != exam_id]
        
        if len(new_list) == len(exam_ids):
            return jsonify({'error': '未找到该考试 ID'}), 404
        
        if save_exam_ids(new_list):
            app.logger.info(f'管理员删除考试 ID 成功：{exam_id}')
            return jsonify({'message': '删除成功', 'exam_ids': new_list})
        else:
            return jsonify({'error': '保存失败'}), 500
    except Exception as e:
        app.logger.error(f'删除考试 ID 时出错：{str(e)}')
        return jsonify({'error': '删除考试 ID 时出错'}), 500

@app.route('/api/admin/exam-ids/move', methods=['POST'])
@csrf_required
def admin_move_exam_id():
    """管理员移动考试 ID 顺序"""
    session_id = request.headers.get('X-Session-ID')
    
    if not session_id or session_id not in sessions or not sessions[session_id].get('is_admin'):
        return jsonify({'error': '未授权访问'}), 403
    
    try:
        data = request.json
        exam_id = data.get('id', '').strip()
        direction = data.get('direction', '').strip()
        
        if not exam_id or direction not in ['up', 'down']:
            return jsonify({'error': '参数错误'}), 400
        
        exam_ids = load_exam_ids()
        index = next((i for i, exam in enumerate(exam_ids) if exam['id'] == exam_id), -1)
        
        if index == -1:
            return jsonify({'error': '未找到该考试 ID'}), 404
        
        new_index = index - 1 if direction == 'up' else index + 1
        
        if new_index < 0 or new_index >= len(exam_ids):
            return jsonify({'error': '无法移动'}), 400
        
        exam_ids[index], exam_ids[new_index] = exam_ids[new_index], exam_ids[index]
        
        if save_exam_ids(exam_ids):
            app.logger.info(f'管理员移动考试 ID 成功：{exam_id} {direction}')
            return jsonify({'message': '移动成功', 'exam_ids': exam_ids})
        else:
            return jsonify({'error': '保存失败'}), 500
    except Exception as e:
        app.logger.error(f'移动考试 ID 时出错：{str(e)}')
        return jsonify({'error': '移动考试 ID 时出错'}), 500

@app.route('/health', methods=['GET'])
def health():
    return jsonify({'status': 'healthy'})

@app.route('/test', methods=['GET'])
def test():
    app.logger.info('收到测试请求')
    return jsonify({'message': '测试成功'})

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=False)
