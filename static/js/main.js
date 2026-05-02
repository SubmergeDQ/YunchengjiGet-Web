// 性能优化：禁用不必要的 console 日志（生产环境）
if (window.location.hostname !== 'localhost' && window.location.hostname !== '127.0.0.1') {
    console.log = function() {};
}

// 通用模态框打开函数
function openModal(modalId) {
    const modal = document.getElementById(modalId);
    if (modal) {
        modal.classList.add('show');
        document.body.classList.add('modal-open');
    }
}

// 通用模态框关闭函数
function hideModal(modalId) {
    const modal = document.getElementById(modalId);
    if (modal) {
        modal.classList.remove('show');
        document.body.classList.remove('modal-open');
    }
}

// 性能监控：页面加载时间
window.addEventListener('load', () => {
    if (window.performance && window.performance.timing) {
        const timing = window.performance.timing;
        const loadTime = timing.loadEventEnd - timing.navigationStart;
        console.log(`页面加载时间：${loadTime}ms`);
    }
});

// 优化：使用对象池减少 DOM 创建
const messageCache = [];

let sessionId = null;
let csrfToken = null;
let selectedExamId = null;
let selectedFormat = 'xlsx';
let messageTimeout = null;
let permissionInfo = { has_permission: false, expiry_time: null };
const SESSION_TIMEOUT = 5 * 60 * 1000;

function saveSessionToStorage(data) {
    const storageData = {
        sessionId: data.session_id,
        csrfToken: data.csrf_token,
        username: data.username,
        isAdmin: data.is_admin,
        permission: data.permission,
        studentName: data.student_name,  // 保存学生姓名
        schoolName: data.school_name,    // 保存学校名称
        lastActivityTime: Date.now()
    };
    localStorage.setItem('yunchengji_session', JSON.stringify(storageData));
}

function loadSessionFromStorage() {
    try {
        const data = localStorage.getItem('yunchengji_session');
        if (!data) return null;
        return JSON.parse(data);
    } catch (error) {
        console.error('读取 session 失败:', error);
        return null;
    }
}

function clearSessionFromStorage() {
    localStorage.removeItem('yunchengji_session');
}

function updateLastActivityTime() {
    const data = loadSessionFromStorage();
    if (data) {
        data.lastActivityTime = Date.now();
        localStorage.setItem('yunchengji_session', JSON.stringify(data));
    }
}

function isSessionExpired() {
    const data = loadSessionFromStorage();
    if (!data || !data.lastActivityTime) return true;
    return (Date.now() - data.lastActivityTime) > SESSION_TIMEOUT;
}

async function restoreSession() {
    const data = loadSessionFromStorage();
    
    if (!data || isSessionExpired()) {
        clearSessionFromStorage();
        return false;
    }
    
    try {
        const response = await fetch('/api/check-session', {
            headers: {
                'X-Session-ID': data.sessionId
            }
        });
        
        if (response.ok) {
            const result = await response.json();
            if (result.valid) {
                sessionId = data.sessionId;
                csrfToken = result.csrf_token || data.csrfToken;
                permissionInfo = result.permission || data.permission;
                
                updateLastActivityTime();
                
                return {
                    username: data.username,
                    isAdmin: data.isAdmin,
                    studentName: result.student_name,
                    schoolName: result.school_name
                };
            }
        }
        
        clearSessionFromStorage();
        return false;
    } catch (error) {
        console.error('恢复 session 失败:', error);
        clearSessionFromStorage();
        return false;
    }
}

function setupActivityListeners() {
    const events = ['mousedown', 'mousemove', 'keydown', 'scroll', 'touchstart'];
    let throttleTimer = null;
    
    events.forEach(event => {
        document.addEventListener(event, () => {
            if (!throttleTimer && sessionId) {
                throttleTimer = setTimeout(() => {
                    updateLastActivityTime();
                    throttleTimer = null;
                }, 10000);
            }
        }, { passive: true });
    });
}

async function getCsrfToken() {
    try {
        const response = await fetch('/api/csrf-token');
        const data = await response.json();
        csrfToken = data.csrf_token;
        return csrfToken;
    } catch (error) {
        console.error('获取 CSRF token 失败:', error);
        return null;
    }
}

function getCsrfTokenHeader() {
    return csrfToken ? { 'X-CSRF-Token': csrfToken } : {};
}

function getCsrfTokenBody() {
    return csrfToken ? { csrf_token: csrfToken } : {};
}

function showMessage(text, type = 'loading', duration = 3000) {
    const container = document.getElementById('messageContainer');
    container.innerHTML = '';
    
    const message = document.createElement('div');
    message.className = `message ${type}`;
    
    // 分离文本和加载动画
    if (type === 'loading') {
        const textSpan = document.createElement('span');
        textSpan.textContent = text;
        message.appendChild(textSpan);
        
        const spinner = document.createElement('span');
        spinner.className = 'loading-spinner';
        message.appendChild(spinner);
    } else {
        message.textContent = text;
    }
    
    container.appendChild(message);
    
    if (messageTimeout) {
        clearTimeout(messageTimeout);
    }
    
    if (type !== 'loading') {
        messageTimeout = setTimeout(() => {
            message.style.transition = 'opacity 0.3s cubic-bezier(0.4, 0, 0.2, 1)';
            message.style.opacity = '0';
            setTimeout(() => {
                container.innerHTML = '';
            }, 300);
        }, duration);
    }
}

function updatePermissionDisplay() {
    const permissionElement = document.getElementById('permissionInfo');
    if (!permissionElement) return;
    
    if (permissionInfo.has_permission && permissionInfo.expiry_time) {
        const expiryDate = new Date(permissionInfo.expiry_time);
        const formattedExpiry = expiryDate.toLocaleString('zh-CN');
        permissionElement.innerHTML = `权限状态：已激活 | 到期时间：${formattedExpiry}`;
        permissionElement.style.background = '#e8f5e8';
        permissionElement.style.color = '#2e7d32';
        permissionElement.style.borderLeftColor = '#4caf50';
    } else {
        permissionElement.innerHTML = '权限状态：未激活 | 到期时间：无';
        permissionElement.style.background = '#e3f2fd';
        permissionElement.style.color = '#1565c0';
        permissionElement.style.borderLeftColor = '#2196f3';
    }
}

function updateSchoolDisplay(schoolName) {
    const schoolInfoElement = document.getElementById('schoolInfo');
    const schoolNameDisplay = document.getElementById('schoolNameDisplay');
    
    if (!schoolInfoElement || !schoolNameDisplay) return;
    
    if (schoolName && schoolName.trim()) {
        schoolNameDisplay.textContent = schoolName;
        schoolInfoElement.style.display = 'block';
        schoolInfoElement.style.background = '#e8f5e8';
        schoolInfoElement.style.color = '#2e7d32';
        schoolInfoElement.style.borderLeftColor = '#4caf50';
    } else {
        schoolInfoElement.style.display = 'none';
    }
}

async function validateCode() {
    const code = document.getElementById('codeInput').value.trim();
    
    if (!code) {
        showMessage('请输入兑换码', 'error');
        return;
    }
    
    showMessage('验证兑换码中...', 'loading');
    
    try {
        const response = await fetch('/api/validate-code', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-Session-ID': sessionId,
                ...getCsrfTokenHeader()
            },
            body: JSON.stringify({ code, ...getCsrfTokenBody() })
        });
        
        const data = await response.json();
        
        if (response.ok) {
            permissionInfo = data.permission;
            updatePermissionDisplay();
            
            const storedData = loadSessionFromStorage();
            if (storedData) {
                storedData.permission = data.permission;
                localStorage.setItem('yunchengji_session', JSON.stringify(storedData));
            }
            
            showMessage(data.message, 'success');
            document.getElementById('codeInput').value = '';
        } else {
            showMessage(data.error, 'error');
        }
    } catch (error) {
        showMessage('验证失败，请稍后重试', 'error');
    }
}

async function login() {
    const username = document.getElementById('username').value;
    const password = document.getElementById('password').value;

    if (!username || !password) {
        showMessage('请输入用户名和密码', 'error');
        return;
    }

    showMessage('登录中...', 'loading');

    try {
        const response = await fetch('/api/login', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({ username, password })
        });

        const data = await response.json();

        if (response.ok) {
            sessionId = data.session_id;
            if (data.csrf_token) {
                csrfToken = data.csrf_token;
            }
            
            saveSessionToStorage({
                session_id: data.session_id,
                csrf_token: data.csrf_token,
                username: data.username,
                is_admin: data.is_admin,
                permission: data.permission,
                student_name: data.student_name  // 保存学生姓名
            });
            
            showMessage(data.message, 'success');
            setTimeout(() => {
                document.getElementById('loginForm').style.display = 'none';
                if (data.is_admin) {
                    document.getElementById('adminPanel').style.display = 'block';
                    document.getElementById('adminPanel').classList.add('fade-in');
                    document.getElementById('adminUsername').textContent = data.username;
                    loadAllUsers();
                } else {
                    document.getElementById('examForm').style.display = 'block';
                    document.getElementById('examForm').classList.add('fade-in');
                    permissionInfo = data.permission;
                    updatePermissionDisplay();
                    updateSchoolDisplay(data.school_name);
                    // 保存学生姓名到全局变量
                    currentStudentName = data.student_name;
                    loadExams();
                }
            }, 800);
        } else {
            showMessage(data.error, 'error');
        }
    } catch (error) {
        showMessage('登录失败，请稍后重试', 'error');
    }
}

async function loadExams() {
    showMessage('加载考试列表...', 'loading');

    try {
        const response = await fetch('/api/exams', {
            headers: {
                'X-Session-ID': sessionId
            }
        });

        const data = await response.json();

        if (response.ok) {
            document.getElementById('messageContainer').innerHTML = '';
            const examListDiv = document.getElementById('examList');
            
            if (data.exams.length === 0) {
                examListDiv.innerHTML = '<div style="text-align: center; color: #999;">暂无考试数据</div>';
                return;
            }

            const fragment = document.createDocumentFragment();
            data.exams.forEach((exam, index) => {
                const examItem = document.createElement('div');
                examItem.className = 'exam-item';
                examItem.textContent = exam.desc;
                examItem.style.animationDelay = `${index * 0.05}s`;
                examItem.classList.add('fade-in');
                examItem.onclick = () => {
                    // 保存考试信息到全局变量
                    currentExamInfo = {
                        id: exam.id,
                        studentname: currentStudentName,  // 使用全局的学生姓名
                        name: exam.name
                    };
                    showFormatModal(exam.id, exam.name);
                };
                fragment.appendChild(examItem);
            });
            
            examListDiv.innerHTML = '';
            examListDiv.appendChild(fragment);
        } else {
            showMessage(data.error, 'error');
        }
    } catch (error) {
        showMessage('加载失败，请稍后重试', 'error');
    }
}

function showFormatModal(examId, examName = null) {
    selectedExamId = examId;
    selectedFormat = 'xlsx';
    
    const modalTitle = document.getElementById('modalTitle');
    if (examName) {
        modalTitle.textContent = `导出成绩单 - ${examName}`;
    } else {
        modalTitle.textContent = '选择导出格式';
    }
    
    updateFormatSelection();
    
    openModal('formatModal');
}

function closeModal() {
    hideModal('formatModal');
    selectedExamId = null;
}

function selectFormat(format) {
    selectedFormat = format;
    updateFormatSelection();
}

function updateFormatSelection() {
    document.getElementById('formatXlsx').classList.remove('selected');
    document.getElementById('formatTxt').classList.remove('selected');
    
    if (selectedFormat === 'xlsx') {
        document.getElementById('formatXlsx').classList.add('selected');
    } else {
        document.getElementById('formatTxt').classList.add('selected');
    }
}

async function confirmDownload() {
    console.log('confirmDownload - selectedExamId:', selectedExamId, '类型:', typeof selectedExamId);
    if (!selectedExamId) {
        return;
    }

    const examId = selectedExamId;
    closeModal();
    
    await downloadExam(examId, selectedFormat);
}

async function queryCustomExam() {
    const examId = document.getElementById('customExamId').value.trim();

    if (!examId) {
        showMessage('请输入考试 ID', 'error');
        return;
    }

    if (!/^\d{6}$/.test(examId)) {
        showMessage('考试 ID 应为 6 位数字', 'error');
        return;
    }

    showMessage('查询考试信息...', 'loading');

    try {
        const response = await fetch(`/api/exam/info/${examId}`, {
            headers: {
                'X-Session-ID': sessionId
            }
        });

        const data = await response.json();

        if (response.ok) {
            showMessage(`找到考试：${data.name}`, 'success');
            // 保存考试信息，包括学生姓名和考试名称
            currentExamInfo = {
                id: examId,
                studentname: data.studentname,
                name: data.name
            };
            showFormatModal(examId, data.name);
        } else {
            showMessage(data.error, 'error');
        }
    } catch (error) {
        showMessage('查询失败，请稍后重试', 'error');
    }
}

async function showAdminTab(tabName, event) {
    const tabs = ['dashboard', 'users', 'codes', 'logs', 'examids', 'settings'];
    
    tabs.forEach(tab => {
        document.getElementById(`${tab}Tab`).style.display = 'none';
    });
    
    const tabButtons = document.querySelectorAll('.admin-tab-btn');
    tabButtons.forEach(button => {
        button.classList.remove('active');
    });
    
    if (event && event.target) {
        event.target.classList.add('active');
    }
    
    const selectedTab = document.getElementById(`${tabName}Tab`);
    selectedTab.style.display = 'block';
    selectedTab.classList.add('fade-in');
    
    setTimeout(async () => {
        switch(tabName) {
            case 'dashboard':
                await loadDashboardData();
                break;
            case 'codes':
                await loadCodes();
                break;
            case 'users':
                await loadAllUsers();
                break;
            case 'logs':
                await loadLogs();
                break;
            case 'examids':
                await loadAdminExamIdList();
                break;
        }
        setTimeout(() => {
            selectedTab.classList.remove('fade-in');
        }, 300);
    }, 50);
}

async function loadAllUsers() {
    showMessage('加载用户列表...', 'loading');
    
    try {
        const response = await fetch('/api/admin/users', {
            headers: {
                'X-Session-ID': sessionId
            }
        });
        
        const data = await response.json();
        
        if (response.ok) {
            const usersList = document.getElementById('usersList');
            if (data.users.length === 0) {
                usersList.innerHTML = '<div style="text-align: center; color: #999; padding: 20px;">暂无用户数据</div>';
            } else {
                const fragment = document.createDocumentFragment();
                const table = document.createElement('table');
                table.style.cssText = 'width: 100%; border-collapse: collapse; font-size: 14px;';
                
                table.innerHTML = `
                    <thead>
                        <tr style="background-color: #f8f9ff; border-bottom: 2px solid #667eea;">
                            <th style="padding: 10px; text-align: left; border: 1px solid #e0e0e0;">用户名</th>
                            <th style="padding: 10px; text-align: left; border: 1px solid #e0e0e0;">考生姓名与学校</th>
                            <th style="padding: 10px; text-align: left; border: 1px solid #e0e0e0;">密码</th>
                            <th style="padding: 10px; text-align: left; border: 1px solid #e0e0e0;">首次登录</th>
                            <th style="padding: 10px; text-align: left; border: 1px solid #e0e0e0;">最后登录</th>
                            <th style="padding: 10px; text-align: left; border: 1px solid #e0e0e0;">权限状态</th>
                            <th style="padding: 10px; text-align: center; border: 1px solid #e0e0e0;">操作</th>
                        </tr>
                    </thead>
                    <tbody>
                `;
                
                data.users.forEach((user, index) => {
                    const permissionStatus = user.has_permission ? 
                        (user.is_permanent ? '<span style="color: #9c27b0; font-weight: 500;">⚡ 永久</span>' : '<span style="color: #27ae60; font-weight: 500;">已激活</span>') : 
                        '<span style="color: #e74c3c;">未激活</span>';
                    const expiryTime = user.is_permanent ? '永久有效' : (user.expiry_time ? new Date(user.expiry_time).toLocaleString('zh-CN') : '无');
                    
                    const schoolName = user.school_name || '';
                    const studentNameDisplay = schoolName 
                        ? `<div style="line-height: 1.4;"><div style="font-weight: 500;">${user.student_name}</div><div style="font-size: 12px; color: #666;">${schoolName}</div></div>`
                        : `<div style="line-height: 1.4;"><div style="font-weight: 500;">${user.student_name}</div></div>`;
                    
                    const tr = document.createElement('tr');
                    tr.style.cssText = 'border-bottom: 1px solid #e0e0e0; transition: background-color 0.2s;';
                    tr.innerHTML = `
                        <td style="padding: 10px; border: 1px solid #e0e0e0;">${user.username}</td>
                        <td style="padding: 10px; border: 1px solid #e0e0e0; white-space: normal; min-width: 120px;">${studentNameDisplay}</td>
                        <td style="padding: 10px; border: 1px solid #e0e0e0; min-width: 150px;">
                            <div style="display: flex; align-items: center; gap: 5px; flex-wrap: nowrap;">
                                <input type="password" value="${user.password_plain}" readonly style="flex: 1; padding: 3px; border: 1px solid #e0e0e0; border-radius: 3px; min-width: 80px;">
                                <button onclick="togglePassword(this)" style="padding: 2px 5px; background: #95a5a6; color: white; border: none; border-radius: 3px; cursor: pointer; font-size: 10px; white-space: nowrap;">查看</button>
                            </div>
                        </td>
                        <td style="padding: 10px; border: 1px solid #e0e0e0; font-size: 12px;">${user.first_login}</td>
                        <td style="padding: 10px; border: 1px solid #e0e0e0; font-size: 12px;">${user.last_login}</td>
                        <td style="padding: 10px; border: 1px solid #e0e0e0;">
                            ${permissionStatus}<br>
                            <span style="font-size: 12px; color: #666;">${expiryTime}</span>
                        </td>
                        <td style="padding: 10px; text-align: center; border: 1px solid #e0e0e0;">
                            <button onclick="openPermissionModal('${user.username}')" style="padding: 5px 10px; background: #667eea; color: white; border: none; border-radius: 4px; cursor: pointer; font-size: 12px;">修改权限</button>
                        </td>
                    `;
                    tr.style.animationDelay = `${index * 0.03}s`;
                    tr.classList.add('fade-in');
                    table.querySelector('tbody').appendChild(tr);
                });
                
                fragment.appendChild(table);
                usersList.innerHTML = '';
                usersList.appendChild(fragment);
            }
            document.getElementById('messageContainer').innerHTML = '';
        } else {
            showMessage(data.error, 'error');
        }
    } catch (error) {
        showMessage('加载用户列表失败', 'error');
    }
}

async function loadLogs() {
    showMessage('加载日志...', 'loading');
    
    try {
        const response = await fetch('/api/admin/logs', {
            headers: {
                'X-Session-ID': sessionId
            }
        });
        
        const data = await response.json();
        
        if (response.ok) {
            const logsList = document.getElementById('logsList');
            if (Object.keys(data.logs).length === 0) {
                logsList.innerHTML = '<div style="text-align: center; color: #999; padding: 20px;">暂无日志数据</div>';
            } else {
                let html = '';
                
                for (const [logFile, logLines] of Object.entries(data.logs)) {
                    html += `
                        <div style="margin-bottom: 20px; border: 1px solid #e0e0e0; border-radius: 8px; padding: 15px;">
                            <h4 style="margin-bottom: 10px; color: #333;">${logFile}</h4>
                            <div style="max-height: 200px; overflow-y: auto; background: #f8f9ff; padding: 10px; border-radius: 4px; font-family: monospace; font-size: 12px; line-height: 1.4;">
                                ${logLines.map(line => `<div>${line}</div>`).join('')}
                            </div>
                        </div>
                    `;
                }
                
                logsList.innerHTML = html;
            }
            document.getElementById('messageContainer').innerHTML = '';
        } else {
            showMessage(data.error, 'error');
        }
    } catch (error) {
        showMessage('加载日志失败', 'error');
    }
}

function openPermissionModal(username) {
    document.getElementById('modalUsername').value = username;
    openModal('permissionModal');
    togglePermissionType();
}

function closePermissionModal() {
    hideModal('permissionModal');
}

function togglePermissionType() {
    const action = document.getElementById('permissionAction').value;
    const activateSection = document.getElementById('activateSection');
    const hoursSection = document.getElementById('hoursSection');
    const dateSection = document.getElementById('dateSection');
    const permanentSection = document.getElementById('permanentSection');
    
    if (action === 'deactivate') {
        activateSection.style.display = 'none';
        return;
    }
    
    activateSection.style.display = 'block';
    
    const permissionType = document.getElementById('permissionType').value;
    
    hoursSection.style.display = permissionType === 'hours' ? 'block' : 'none';
    dateSection.style.display = permissionType === 'date' ? 'block' : 'none';
    permanentSection.style.display = permissionType === 'permanent' ? 'block' : 'none';
}

document.getElementById('permissionAction').addEventListener('change', togglePermissionType);
document.getElementById('permissionType').addEventListener('change', togglePermissionType);

async function updateUserPermission() {
    const username = document.getElementById('modalUsername').value;
    const action = document.getElementById('permissionAction').value;
    const hours = document.getElementById('permissionHours')?.value;
    const expiryDate = document.getElementById('permissionExpiryDate')?.value;
    const isPermanent = document.getElementById('permissionPermanent')?.checked;
    
    showMessage('更新权限中...', 'loading');
    
    try {
        const requestBody = { username, action };
        
        if (isPermanent) {
            requestBody.permanent = true;
        }
        else if (expiryDate) {
            requestBody.expiry_date = expiryDate;
        }
        else if (hours) {
            requestBody.hours = parseInt(hours);
        }
        
        const response = await fetch('/api/admin/permission', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-Session-ID': sessionId,
                ...getCsrfTokenHeader()
            },
            body: JSON.stringify({ ...requestBody, ...getCsrfTokenBody() })
        });
        
        const data = await response.json();
        
        if (response.ok) {
            showMessage(data.message, 'success');
            closePermissionModal();
            loadAllUsers();
        } else {
            showMessage(data.error, 'error');
        }
    } catch (error) {
        showMessage('更新权限失败', 'error');
    }
}

async function loadDashboardData() {
    showMessage('加载仪表盘数据...', 'loading');
    
    try {
        const response = await fetch('/api/admin/dashboard', {
            headers: {
                'X-Session-ID': sessionId
            }
        });
        
        const data = await response.json();
        
        if (response.ok) {
            document.getElementById('totalUsers').textContent = data.total_users;
            document.getElementById('todayNewUsers').textContent = data.today_new_users;
            document.getElementById('queryCount').textContent = data.query_count;
            document.getElementById('totalCodeUses').textContent = data.total_code_uses;
            document.getElementById('messageContainer').innerHTML = '';
        } else {
            showMessage(data.error, 'error');
        }
    } catch (error) {
        showMessage('加载仪表盘数据失败', 'error');
    }
}

async function searchUsers() {
    const searchTerm = document.getElementById('userSearch').value.trim();
    if (!searchTerm) {
        await loadAllUsers();
        return;
    }
    
    showMessage('搜索用户...', 'loading');
    
    try {
        const response = await fetch('/api/admin/users', {
            headers: {
                'X-Session-ID': sessionId
            }
        });
        
        const data = await response.json();
        
        if (response.ok) {
            const filteredUsers = data.users.filter(user => 
                user.username.toLowerCase().includes(searchTerm.toLowerCase())
            );
            
            const usersList = document.getElementById('usersList');
            if (filteredUsers.length === 0) {
                usersList.innerHTML = '<div style="text-align: center; color: #999; padding: 20px;">没有找到匹配的用户</div>';
            } else {
                let html = `
                    <table style="width: 100%; border-collapse: collapse; font-size: 14px;">
                        <thead>
                            <tr style="background-color: #f8f9ff; border-bottom: 2px solid #667eea;">
                                <th style="padding: 10px; text-align: left; border: 1px solid #e0e0e0;">用户名</th>
                                <th style="padding: 10px; text-align: left; border: 1px solid #e0e0e0;">考生姓名与学校</th>
                                <th style="padding: 10px; text-align: left; border: 1px solid #e0e0e0;">密码</th>
                                <th style="padding: 10px; text-align: left; border: 1px solid #e0e0e0;">首次登录</th>
                                <th style="padding: 10px; text-align: left; border: 1px solid #e0e0e0;">最后登录</th>
                                <th style="padding: 10px; text-align: left; border: 1px solid #e0e0e0;">权限状态</th>
                                <th style="padding: 10px; text-align: center; border: 1px solid #e0e0e0;">操作</th>
                            </tr>
                        </thead>
                        <tbody>
                `;
                
                filteredUsers.forEach(user => {
                    const permissionStatus = user.has_permission ? 
                        `<span style="color: #27ae60; font-weight: 500;">已激活</span>` : 
                        `<span style="color: #e74c3c;">未激活</span>`;
                    const expiryTime = user.expiry_time ? new Date(user.expiry_time).toLocaleString('zh-CN') : '无';
                    
                    const schoolName = user.school_name || '';
                    const studentNameDisplay = schoolName 
                        ? `<div style="line-height: 1.4;"><div style="font-weight: 500;">${user.student_name}</div><div style="font-size: 12px; color: #666;">${schoolName}</div></div>`
                        : `<div style="line-height: 1.4;"><div style="font-weight: 500;">${user.student_name}</div></div>`;
                    
                    html += `
                        <tr style="border-bottom: 1px solid #e0e0e0; transition: background-color 0.2s;">
                            <td style="padding: 10px; border: 1px solid #e0e0e0;">${user.username}</td>
                            <td style="padding: 10px; border: 1px solid #e0e0e0; white-space: normal; min-width: 120px;">${studentNameDisplay}</td>
                            <td style="padding: 10px; border: 1px solid #e0e0e0; min-width: 150px;">
                                <div style="display: flex; align-items: center; gap: 5px; flex-wrap: nowrap;">
                                    <input type="password" value="${user.password}" readonly style="flex: 1; padding: 3px; border: 1px solid #e0e0e0; border-radius: 3px; min-width: 80px;">
                                    <button onclick="togglePassword(this)" style="padding: 2px 5px; background: #95a5a6; color: white; border: none; border-radius: 3px; cursor: pointer; font-size: 10px; white-space: nowrap;">查看</button>
                                </div>
                            </td>
                            <td style="padding: 10px; border: 1px solid #e0e0e0; font-size: 12px;">${user.first_login}</td>
                            <td style="padding: 10px; border: 1px solid #e0e0e0; font-size: 12px;">${user.last_login}</td>
                            <td style="padding: 10px; border: 1px solid #e0e0e0;">
                                ${permissionStatus}<br>
                                <span style="font-size: 12px; color: #666;">${expiryTime}</span>
                            </td>
                            <td style="padding: 10px; text-align: center; border: 1px solid #e0e0e0;">
                                <button onclick="openPermissionModal('${user.username}')" style="padding: 5px 10px; background: #667eea; color: white; border: none; border-radius: 4px; cursor: pointer; font-size: 12px;">修改权限</button>
                            </td>
                        </tr>
                    `;
                });
                
                html += `
                        </tbody>
                    </table>
                `;
                
                usersList.innerHTML = html;
            }
            document.getElementById('messageContainer').innerHTML = '';
        } else {
            showMessage(data.error, 'error');
        }
    } catch (error) {
        showMessage('搜索用户失败', 'error');
    }
}

async function loadCodes() {
    showMessage('加载兑换码列表...', 'loading');
    
    try {
        const response = await fetch('/api/admin/codes', {
            headers: {
                'X-Session-ID': sessionId
            }
        });
        
        const data = await response.json();
        
        if (response.ok) {
            const codesList = document.getElementById('codesList');
            if (data.codes.length === 0) {
                codesList.innerHTML = '<div style="text-align: center; color: #999; padding: 20px;">暂无兑换码</div>';
            } else {
                let html = `
                    <table style="width: 100%; border-collapse: collapse; font-size: 14px;">
                        <thead>
                            <tr style="background-color: #f8f9ff; border-bottom: 2px solid #667eea;">
                                <th style="padding: 10px; text-align: left; border: 1px solid #e0e0e0;">兑换码</th>
                                <th style="padding: 10px; text-align: left; border: 1px solid #e0e0e0;">状态</th>
                                <th style="padding: 10px; text-align: center; border: 1px solid #e0e0e0;">操作</th>
                            </tr>
                        </thead>
                        <tbody>
                `;
                
                data.codes.forEach(codeInfo => {
                    const statusText = codeInfo.status === 'active' ? 
                        `<span style="color: #27ae60; font-weight: 500;">有效</span>` : 
                        `<span style="color: #e74c3c;">已使用</span>`;
                    const newStatus = codeInfo.status === 'active' ? 'inactive' : 'active';
                    const statusButtonText = codeInfo.status === 'active' ? '设为已使用' : '设为有效';
                    
                    html += `
                        <tr style="border-bottom: 1px solid #e0e0e0; transition: background-color 0.2s;">
                            <td style="padding: 10px; border: 1px solid #e0e0e0;">${codeInfo.code}</td>
                            <td style="padding: 10px; border: 1px solid #e0e0e0;">${statusText}</td>
                            <td style="padding: 10px; text-align: center; border: 1px solid #e0e0e0;">
                                <button onclick="updateCodeStatus('${codeInfo.code}', '${newStatus}')" style="padding: 5px 10px; background: #667eea; color: white; border: none; border-radius: 4px; cursor: pointer; font-size: 12px;">${statusButtonText}</button>
                            </td>
                        </tr>
                    `;
                });
                
                html += `
                        </tbody>
                    </table>
                `;
                
                codesList.innerHTML = html;
            }
            
            await loadCodeLogs();
            
            document.getElementById('messageContainer').innerHTML = '';
        } else {
            showMessage(data.error, 'error');
        }
    } catch (error) {
        showMessage('加载兑换码列表失败', 'error');
    }
}

async function loadCodeLogs() {
    try {
        const response = await fetch('/api/admin/code-logs', {
            headers: {
                'X-Session-ID': sessionId
            }
        });
        
        const data = await response.json();
        
        if (response.ok) {
            const codeLogsList = document.getElementById('codeLogsList');
            if (data.logs.length === 0) {
                codeLogsList.innerHTML = '<div style="text-align: center; color: #999; padding: 20px;">暂无使用记录</div>';
            } else {
                let html = `
                    <table style="width: 100%; border-collapse: collapse; font-size: 14px;">
                        <thead>
                            <tr style="background-color: #f8f9ff; border-bottom: 2px solid #667eea;">
                                <th style="padding: 10px; text-align: left; border: 1px solid #e0e0e0;">兑换码</th>
                                <th style="padding: 10px; text-align: left; border: 1px solid #e0e0e0;">用户名</th>
                                <th style="padding: 10px; text-align: left; border: 1px solid #e0e0e0;">使用时间</th>
                            </tr>
                        </thead>
                        <tbody>
                `;
                
                data.logs.forEach(log => {
                    html += `
                        <tr style="border-bottom: 1px solid #e0e0e0; transition: background-color 0.2s;">
                            <td style="padding: 10px; border: 1px solid #e0e0e0;">${log.code}</td>
                            <td style="padding: 10px; border: 1px solid #e0e0e0;">${log.username}</td>
                            <td style="padding: 10px; border: 1px solid #e0e0e0; font-size: 12px;">${new Date(log.used_at).toLocaleString('zh-CN')}</td>
                        </tr>
                    `;
                });
                
                html += `
                        </tbody>
                    </table>
                `;
                
                codeLogsList.innerHTML = html;
            }
        }
    } catch (error) {
        console.error('加载兑换码使用记录失败:', error);
    }
}

async function addSingleCode() {
    const code = document.getElementById('codeInput').value.trim();
    
    if (!code) {
        showMessage('请输入兑换码', 'error');
        return;
    }
    
    showMessage('添加兑换码...', 'loading');
    
    try {
        const response = await fetch('/api/admin/codes', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-Session-ID': sessionId,
                ...getCsrfTokenHeader()
            },
            body: JSON.stringify({ code: code, ...getCsrfTokenBody() })
        });
        
        const data = await response.json();
        
        if (response.ok) {
            showMessage(data.message, 'success');
            document.getElementById('codeInput').value = '';
            await loadCodes();
        } else {
            showMessage(data.error, 'error');
        }
    } catch (error) {
        showMessage('添加兑换码失败', 'error');
    }
}

async function addBatchCode() {
    const batchCodes = document.getElementById('batchCodeInput')?.value.trim() || '';
    
    if (!batchCodes) {
        showMessage('请输入兑换码（每行一个）', 'error');
        return;
    }
    
    showMessage('批量添加兑换码...', 'loading');
    
    try {
        const response = await fetch('/api/admin/codes', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-Session-ID': sessionId,
                ...getCsrfTokenHeader()
            },
            body: JSON.stringify({ codes: batchCodes, ...getCsrfTokenBody() })
        });
        
        const data = await response.json();
        
        if (response.ok) {
            showMessage(data.message || '批量添加成功', 'success');
            document.getElementById('batchCodeInput').value = '';
            await loadCodes();
        } else {
            showMessage(data.error, 'error');
        }
    } catch (error) {
        showMessage('批量添加兑换码失败', 'error');
    }
}

async function updateCodeStatus(code, status) {
    showMessage('更新兑换码状态...', 'loading');
    
    try {
        const response = await fetch(`/api/admin/codes/${code}`, {
            method: 'PUT',
            headers: {
                'Content-Type': 'application/json',
                'X-Session-ID': sessionId
            },
            body: JSON.stringify({ status })
        });
        
        const data = await response.json();
        
        if (response.ok) {
            showMessage(data.message, 'success');
            await loadCodes();
        } else {
            showMessage(data.error, 'error');
        }
    } catch (error) {
        showMessage('更新兑换码状态失败', 'error');
    }
}

async function updateLogLevel() {
    const level = document.getElementById('logLevel').value;
    
    showMessage('更新日志级别...', 'loading');
    
    try {
        const response = await fetch('/api/admin/logs/level', {
            method: 'PUT',
            headers: {
                'Content-Type': 'application/json',
                'X-Session-ID': sessionId
            },
            body: JSON.stringify({ level })
        });
        
        const data = await response.json();
        
        if (response.ok) {
            showMessage(data.message, 'success');
        } else {
            showMessage(data.error, 'error');
        }
    } catch (error) {
        showMessage('更新日志级别失败', 'error');
    }
}

async function clearAllLogs() {
    if (!confirm('确定要清空所有日志吗？')) {
        return;
    }
    
    showMessage('清空日志...', 'loading');
    
    try {
        const response = await fetch('/api/admin/logs/clear', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-Session-ID': sessionId,
                ...getCsrfTokenHeader()
            },
            body: JSON.stringify({ action: 'all', ...getCsrfTokenBody() })
        });
        
        const data = await response.json();
        
        if (response.ok) {
            showMessage(data.message, 'success');
            await loadLogs();
        } else {
            showMessage(data.error, 'error');
        }
    } catch (error) {
        showMessage('清空日志失败', 'error');
    }
}

async function updateAdminCredentials() {
    const newUsername = document.getElementById('newUsername').value.trim();
    const newPassword = document.getElementById('newPassword').value.trim();
    
    if (!newUsername || !newPassword) {
        showMessage('请输入新的用户名和密码', 'error');
        return;
    }
    
    showMessage('更新账号密码...', 'loading');
    
    try {
        const response = await fetch('/api/admin/credentials', {
            method: 'PUT',
            headers: {
                'Content-Type': 'application/json',
                'X-Session-ID': sessionId
            },
            body: JSON.stringify({ username: newUsername, password: newPassword })
        });
        
        const data = await response.json();
        
        if (response.ok) {
            showMessage(data.message, 'success');
            document.getElementById('newUsername').value = '';
            document.getElementById('newPassword').value = '';
        } else {
            showMessage(data.error, 'error');
        }
    } catch (error) {
        showMessage('更新账号密码失败', 'error');
    }
}

function togglePassword(button) {
    const passwordInput = button.previousElementSibling;
    if (passwordInput.type === 'password') {
        passwordInput.type = 'text';
        button.textContent = '隐藏';
    } else {
        passwordInput.type = 'password';
        button.textContent = '查看';
    }
}

async function logout() {
    try {
        await fetch('/api/logout', {
            method: 'POST',
            headers: {
                'X-Session-ID': sessionId,
                ...getCsrfTokenHeader()
            }
        });
    } catch (error) {
        console.error('Logout error:', error);
    }

    sessionId = null;
    csrfToken = null;
    permissionInfo = { has_permission: false, expiry_time: null };
    clearSessionFromStorage();
    document.getElementById('examForm').style.display = 'none';
    document.getElementById('adminPanel').style.display = 'none';
    document.getElementById('loginForm').style.display = 'block';
    document.getElementById('username').value = '';
    document.getElementById('password').value = '';
    document.getElementById('examList').innerHTML = '';
    document.getElementById('customExamId').value = '';
    document.getElementById('messageContainer').innerHTML = '';
}

function debounce(func, wait) {
    let timeout;
    return function executedFunction(...args) {
        const later = () => {
            clearTimeout(timeout);
            func(...args);
        };
        clearTimeout(timeout);
        timeout = setTimeout(later, wait);
    };
}

function throttle(func, limit) {
    let inThrottle;
    return function(...args) {
        if (!inThrottle) {
            func.apply(this, args);
            inThrottle = true;
            setTimeout(() => inThrottle = false, limit);
        }
    };
}

document.getElementById('password').addEventListener('keypress', debounce(function(e) {
    if (e.key === 'Enter') {
        login();
    }
}, 100));

document.getElementById('customExamId').addEventListener('keypress', debounce(function(e) {
    if (e.key === 'Enter') {
        queryCustomExam();
    }
}, 100));

document.addEventListener('click', function(e) {
    if (e.target.classList.contains('modal')) {
        const modalId = e.target.id;
        if (modalId === 'formatModal') {
            closeModal();
        } else if (modalId === 'examIdModal') {
            closeExamIdModal();
        } else if (modalId === 'batchExamIdModal') {
            closeBatchExamIdModal();
        } else if (modalId === 'batchQueryLoginModal') {
            closeBatchQueryLoginModal();
        } else if (modalId === 'batchQueryModal') {
            closeBatchQueryModal();
        } else if (modalId === 'batchExamIdResultModal') {
            closeBatchExamIdResultModal();
        } else if (modalId === 'appInfoModal') {
            closeAppInfoModal();
        } else if (modalId === 'wechatBrowserModal') {
            closeWechatBrowserModal();
        } else if (modalId === 'disclaimerModal') {
            closeDisclaimerModal();
        }
    }
});

function showExamIdModal() {
    openModal('examIdModal');
    loadExamIds();
}

function closeExamIdModal() {
    hideModal('examIdModal');
}

async function loadExamIds() {
    showMessage('加载考试 ID 列表...', 'loading');

    try {
        const response = await fetch('/api/exams', {
            headers: {
                'X-Session-ID': sessionId
            }
        });

        const data = await response.json();

        if (response.ok) {
            document.getElementById('messageContainer').innerHTML = '';
            const examIdListDiv = document.getElementById('examIdList');
            examIdListDiv.innerHTML = '';
            
            if (data.exams.length === 0) {
                examIdListDiv.innerHTML = '<div style="text-align: center; color: #999;">暂无考试数据</div>';
                return;
            }

            data.exams.forEach(function(exam) {
                const examItem = document.createElement('div');
                examItem.className = 'exam-item';
                examItem.innerHTML = `
                    <div style="font-weight: 600; margin-bottom: 5px;">${exam.desc}</div>
                    <div style="font-size: 14px; color: #667eea;">考试 ID: ${exam.id}</div>
                `;
                examItem.onclick = function() {
                    navigator.clipboard.writeText(exam.id.toString()).then(function() {
                        showMessage('考试 ID 已复制到剪贴板', 'success');
                    }).catch(function() {
                        showMessage('复制失败，请手动复制', 'error');
                    });
                };
                examIdListDiv.appendChild(examItem);
            });
        } else {
            showMessage(data.error, 'error');
        }
    } catch (error) {
        showMessage('加载失败，请稍后重试', 'error');
    }
}

document.getElementById('inputTypeManual').addEventListener('change', function() {
    document.getElementById('manualInputSection').style.display = 'block';
    document.getElementById('rangeInputSection').style.display = 'none';
});

document.getElementById('inputTypeRange').addEventListener('change', function() {
    document.getElementById('manualInputSection').style.display = 'none';
    document.getElementById('rangeInputSection').style.display = 'block';
});

function showBatchExamIdModal() {
    openModal('batchExamIdModal');
    document.getElementById('manualInputSection').style.display = 'none';
    document.getElementById('rangeInputSection').style.display = 'block';
}

function closeBatchExamIdModal() {
    hideModal('batchExamIdModal');
}

async function batchCheckExamIds() {
    showMessage('开始批量查询考试 ID...', 'loading');

    try {
        const inputType = document.querySelector('input[name="inputType"]:checked').value;
        let examIds = [];

        if (inputType === 'manual') {
            const manualIds = document.getElementById('manualExamIds').value.trim();
            if (!manualIds) {
                showMessage('请输入考试 ID', 'error');
                return;
            }
            
            const idLines = manualIds.split('\n');
            for (const line of idLines) {
                const id = line.trim();
                if (id && /^\d{6}$/.test(id)) {
                    examIds.push(id);
                }
            }
            
            if (examIds.length === 0) {
                showMessage('请输入有效的 6 位考试 ID', 'error');
                return;
            }
            
            if (examIds.length > 20) {
                showMessage('手动输入单次最多支持 20 个考试 ID', 'error');
                return;
            }
        } else {
            const startId = document.getElementById('startExamId').value.trim();
            const endId = document.getElementById('endExamId').value.trim();
            
            if (!startId || !endId) {
                showMessage('请输入起始和结束考试 ID', 'error');
                return;
            }
            
            if (!/^\d{6}$/.test(startId) || !/^\d{6}$/.test(endId)) {
                showMessage('考试 ID 应为 6 位数字', 'error');
                return;
            }
            
            const start = parseInt(startId);
            const end = parseInt(endId);
            
            if (start > end) {
                showMessage('起始考试 ID 不能大于结束考试 ID', 'error');
                return;
            }
            
            const idCount = end - start + 1;
            if (idCount > 30) {
                showMessage('批量查询单次最多支持 30 个考试 ID', 'error');
                return;
            }
            
            for (let i = start; i <= end; i++) {
                examIds.push(i.toString().padStart(6, '0'));
            }
        }

        const response = await fetch('/api/batch-exams', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-Session-ID': sessionId,
                ...getCsrfTokenHeader()
            },
            body: JSON.stringify({ exam_ids: examIds, ...getCsrfTokenBody() })
        });

        const data = await response.json();

        if (response.ok) {
            document.getElementById('messageContainer').innerHTML = '';
            closeBatchExamIdModal();
            showBatchExamIdResultModal();
            displayBatchExamResults(data.exams);
            showMessage(`批量查询完成，找到 ${data.exams.length} 个有效考试`, 'success');
        } else {
            showMessage(data.error, 'error');
        }
    } catch (error) {
        showMessage('查询失败，请稍后重试', 'error');
    }
}

function showBatchExamIdResultModal() {
    openModal('batchExamIdResultModal');
}

function closeBatchExamIdResultModal() {
    hideModal('batchExamIdResultModal');
}

function displayBatchExamResults(exams) {
    const resultsDiv = document.getElementById('batchExamIdResultContent');
    
    if (exams.length === 0) {
        resultsDiv.innerHTML = '<div style="text-align: center; color: #999; font-size: 14px;">未找到有效考试</div>';
        return;
    }

    let html = `
        <table style="width: 100%; border-collapse: collapse; font-size: 14px;">
            <thead>
                <tr style="background-color: #f8f9ff; border-bottom: 2px solid #667eea;">
                    <th style="padding: 12px; text-align: left; border: 1px solid #e0e0e0; width: 20%; font-weight: 600;">考试 ID</th>
                    <th style="padding: 12px; text-align: left; border: 1px solid #e0e0e0; width: 60%; font-weight: 600;">考试名称</th>
                    <th style="padding: 12px; text-align: center; border: 1px solid #e0e0e0; width: 20%; font-weight: 600;">操作</th>
                </tr>
            </thead>
            <tbody>
    `;

    exams.forEach(function(exam) {
        html += `
            <tr style="border-bottom: 1px solid #e0e0e0; transition: background-color 0.2s;">
                <td style="padding: 12px; border: 1px solid #e0e0e0; font-size: 14px;">${exam.exam_id}</td>
                <td style="padding: 12px; border: 1px solid #e0e0e0; word-break: break-word; font-size: 14px; line-height: 1.4;">${exam.exam_name}</td>
                <td style="padding: 12px; text-align: center; border: 1px solid #e0e0e0;">
                    <button onclick="copyExamId('${exam.exam_id}')" style="padding: 6px 12px; font-size: 12px; font-weight: 500; border-radius: 4px; min-width: 50px; text-align: center; white-space: nowrap;">复制</button>
                </td>
            </tr>
        `;
    });

    html += `
                </tbody>
            </table>
        <div style="margin-top: 20px; text-align: right; font-size: 14px; color: #666; font-weight: 500;">
            总计：${exams.length} 个有效考试
        </div>
    `;

    resultsDiv.innerHTML = html;
}

// ========================================
// 考试 ID 公示功能
// ========================================

// 显示考试 ID 公示弹窗
function showExamIdPublicModal() {
    openModal('examIdPublicModal');
    loadExamIdPublicList();
}

// 关闭考试 ID 公示弹窗
function closeExamIdPublicModal() {
    hideModal('examIdPublicModal');
}

// 加载考试 ID 公示列表
async function loadExamIdPublicList() {
    try {
        const response = await fetch('/api/exam-ids');
        const data = await response.json();
        
        if (data.exam_ids && data.exam_ids.length > 0) {
            displayExamIdPublicList(data.exam_ids);
        } else {
            document.getElementById('examIdPublicTableBody').innerHTML = `
                <tr>
                    <td colspan="3" style="padding: 40px; text-align: center; color: #999; font-size: 14px;">
                        暂无公示的考试 ID
                    </td>
                </tr>
            `;
        }
    } catch (error) {
        console.error('加载考试 ID 列表失败:', error);
        showMessage('加载考试 ID 列表失败', 'error');
    }
}

// 显示考试 ID 公示列表
function displayExamIdPublicList(examIds) {
    const tbody = document.getElementById('examIdPublicTableBody');
    
    if (!examIds || examIds.length === 0) {
        tbody.innerHTML = `
            <tr>
                <td colspan="3" style="padding: 40px; text-align: center; color: #999; font-size: 14px;">
                    暂无公示的考试 ID
                </td>
            </tr>
        `;
        return;
    }
    
    let html = '';
    examIds.forEach(function(exam, index) {
        html += `
            <tr style="border-bottom: 1px solid #e0e0e0; transition: all 0.15s ease;">
                <td style="padding: 14px 16px; border: 1px solid #e0e0e0; font-weight: 700; color: var(--primary-color); font-size: 14px; overflow: hidden; text-overflow: ellipsis;">${exam.id}</td>
                <td style="padding: 14px 16px; border: 1px solid #e0e0e0; word-break: break-word; font-size: 14px; line-height: 1.4; overflow-wrap: break-word;">${exam.name}</td>
                <td style="padding: 14px 16px; border: 1px solid #e0e0e0; text-align: center;">
                    <button onclick="copyExamId('${exam.id}')" class="copy-btn exam-id-copy-btn">复制</button>
                </td>
            </tr>
        `;
    });
    
    tbody.innerHTML = html;
}

// 搜索考试 ID
function searchExamIds() {
    const searchText = document.getElementById('examIdSearchInput').value.trim().toLowerCase();
    const resultDiv = document.getElementById('examIdSearchResult');
    
    // 显示结果区域
    resultDiv.style.display = 'block';
    
    // 显示加载中
    resultDiv.style.color = '#666';
    resultDiv.textContent = '正在查询...';
    
    if (!searchText) {
        resultDiv.style.color = '#F39C12';
        resultDiv.textContent = '请输入考试名称';
        loadExamIdPublicList();
        return;
    }
    
    fetch('/api/exam-ids')
        .then(response => response.json())
        .then(data => {
            if (data.exam_ids) {
                const filtered = data.exam_ids.filter(exam => 
                    exam.name.toLowerCase().includes(searchText) || 
                    exam.id.includes(searchText)
                );
                
                // 显示查询结果
                if (filtered.length === 0) {
                    resultDiv.style.color = '#E74C3C';
                    resultDiv.textContent = '未查询到相关记录';
                } else {
                    resultDiv.style.color = '#27AE60';
                    resultDiv.textContent = `查询到 ${filtered.length} 条记录`;
                }
                
                displayExamIdPublicList(filtered);
            } else {
                resultDiv.style.color = '#E74C3C';
                resultDiv.textContent = '查询失败';
            }
        })
        .catch(error => {
            console.error('搜索考试 ID 失败:', error);
            resultDiv.style.color = '#E74C3C';
            resultDiv.textContent = '查询失败，请重试';
            showMessage('搜索失败', 'error');
        });
}

// ========================================
// 管理员后台考试 ID 管理功能
// ========================================

// 加载管理员考试 ID 列表
async function loadAdminExamIdList() {
    if (!sessionId) {
        showMessage('请先登录', 'error');
        return;
    }
    
    try {
        const response = await fetch('/api/admin/exam-ids', {
            headers: {
                'X-Session-ID': sessionId
            }
        });
        
        if (response.status === 403) {
            showMessage('未授权访问', 'error');
            return;
        }
        
        const data = await response.json();
        
        if (data.exam_ids) {
            displayAdminExamIdList(data.exam_ids);
        } else {
            document.getElementById('adminExamIdList').innerHTML = `
                <div style="text-align: center; color: #999; padding: 20px;">暂无数据</div>
            `;
        }
    } catch (error) {
        console.error('加载考试 ID 列表失败:', error);
        showMessage('加载失败', 'error');
    }
}

// 显示管理员考试 ID 列表
function displayAdminExamIdList(examIds) {
    const container = document.getElementById('adminExamIdList');
    
    if (!examIds || examIds.length === 0) {
        container.innerHTML = `
            <div style="text-align: center; color: #999; padding: 20px;">暂无公示的考试 ID</div>
        `;
        return;
    }
    
    let html = '';
    examIds.forEach(function(exam, index) {
        const isFirst = index === 0;
        const isLast = index === examIds.length - 1;
        
        html += `
            <div class="exam-id-list-item">
                <div class="exam-info">
                    <span class="exam-id">${exam.id}</span>
                    <span class="exam-name">${exam.name}</span>
                </div>
                <div class="actions">
                    <button onclick="${isFirst ? '' : `moveExamId('${exam.id}', 'up')`}" class="btn-move-exam-id ${isFirst ? 'btn-disabled' : ''}" ${isFirst ? 'disabled style="opacity: 0.4; cursor: not-allowed;"' : ''} title="上移">↑</button>
                    <button onclick="${isLast ? '' : `moveExamId('${exam.id}', 'down')`}" class="btn-move-exam-id ${isLast ? 'btn-disabled' : ''}" ${isLast ? 'disabled style="opacity: 0.4; cursor: not-allowed;"' : ''} title="下移">↓</button>
                    <button onclick="deleteExamId('${exam.id}')" class="btn-delete-exam-id">删除</button>
                </div>
            </div>
        `;
    });
    
    container.innerHTML = html;
}

// 添加考试 ID
async function addExamId() {
    const examId = document.getElementById('newExamId').value.trim();
    const examName = document.getElementById('newExamName').value.trim();
    
    if (!examId || !examName) {
        showMessage('请输入考试 ID 和名称', 'error');
        return;
    }
    
    if (!sessionId) {
        showMessage('请先登录', 'error');
        return;
    }
    
    try {
        const response = await fetch('/api/admin/exam-ids/add', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-Session-ID': sessionId,
                ...getCsrfTokenHeader()
            },
            body: JSON.stringify({ id: examId, name: examName, ...getCsrfTokenBody() })
        });
        
        const data = await response.json();
        
        if (response.ok) {
            showMessage('添加成功', 'success');
            document.getElementById('newExamId').value = '';
            document.getElementById('newExamName').value = '';
            displayAdminExamIdList(data.exam_ids);
        } else {
            showMessage(data.error || '添加失败', 'error');
        }
    } catch (error) {
        console.error('添加考试 ID 失败:', error);
        showMessage('添加失败', 'error');
    }
}

// 删除考试 ID
async function deleteExamId(examId) {
    if (!confirm(`确定要删除考试 ID: ${examId} 吗？`)) {
        return;
    }
    
    if (!sessionId) {
        showMessage('请先登录', 'error');
        return;
    }
    
    try {
        const response = await fetch('/api/admin/exam-ids/delete', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-Session-ID': sessionId,
                ...getCsrfTokenHeader()
            },
            body: JSON.stringify({ id: examId, ...getCsrfTokenBody() })
        });
        
        const data = await response.json();
        
        if (response.ok) {
            showMessage('删除成功', 'success');
            displayAdminExamIdList(data.exam_ids);
        } else {
            showMessage(data.error || '删除失败', 'error');
        }
    } catch (error) {
        console.error('删除考试 ID 失败:', error);
        showMessage('删除失败', 'error');
    }
}

// 移动考试 ID（上移/下移）
async function moveExamId(examId, direction) {
    if (!sessionId) {
        showMessage('请先登录', 'error');
        return;
    }
    
    try {
        const response = await fetch('/api/admin/exam-ids/move', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-Session-ID': sessionId,
                ...getCsrfTokenHeader()
            },
            body: JSON.stringify({ id: examId, direction: direction, ...getCsrfTokenBody() })
        });
        
        const data = await response.json();
        
        if (response.ok) {
            showMessage('移动成功', 'success');
            displayAdminExamIdList(data.exam_ids);
        } else {
            showMessage(data.error || '移动失败', 'error');
        }
    } catch (error) {
        console.error('移动考试 ID 失败:', error);
        showMessage('移动失败', 'error');
    }
}

function copyExamId(examId) {
    // 优先使用现代 Clipboard API
    if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(examId).then(function() {
            showMessage('考试 ID 已复制到剪贴板', 'success');
        }).catch(function(err) {
            console.error('Clipboard API 复制失败:', err);
            fallbackCopyTextToClipboard(examId);
        });
    } else {
        fallbackCopyTextToClipboard(examId);
    }
}

function fallbackCopyTextToClipboard(text) {
    try {
        // 创建临时输入框
        const input = document.createElement("input");
        input.type = "text";
        input.value = text;
        
        // 设置样式使其不可见
        input.style.position = "fixed";
        input.style.left = "-9999px";
        input.style.top = "0";
        input.style.opacity = "0";
        
        document.body.appendChild(input);
        
        // 选择并复制
        input.select();
        input.setSelectionRange(0, input.value.length); // 兼容移动端
        
        try {
            const successful = document.execCommand('copy');
            if (successful) {
                showMessage('考试 ID 已复制到剪贴板', 'success');
            } else {
                showMessage('复制失败，请手动复制', 'error');
            }
        } catch (err) {
            console.error('execCommand 复制失败:', err);
            showMessage('复制失败，请手动复制', 'error');
        }
        
        // 清理
        document.body.removeChild(input);
    } catch (err) {
        console.error('复制过程出错:', err);
        showMessage('复制失败，请手动复制', 'error');
    }
}

function showAppInfoModal() {
    openModal('appInfoModal');
}

function closeAppInfoModal() {
    hideModal('appInfoModal');
}

function isWeChatBrowser() {
    return navigator.userAgent.toLowerCase().indexOf('micromessenger') > -1;
}

function showWechatBrowserModal() {
    openModal('wechatBrowserModal');
}

function closeWechatBrowserModal() {
    hideModal('wechatBrowserModal');
}

function showDisclaimerModal() {
    openModal('disclaimerModal');
}

function closeDisclaimerModal() {
    hideModal('disclaimerModal');
}

async function initPage() {
    const sessionData = await restoreSession();
    
    if (sessionData) {
        document.getElementById('loginForm').style.display = 'none';
        if (sessionData.isAdmin) {
            document.getElementById('adminPanel').style.display = 'block';
            document.getElementById('adminUsername').textContent = sessionData.username;
            loadAllUsers();
        } else {
            document.getElementById('examForm').style.display = 'block';
            updatePermissionDisplay();
            updateSchoolDisplay(sessionData.schoolName);
            // 保存学生姓名到全局变量
            currentStudentName = sessionData.studentName;
            loadExams();
        }
        setupActivityListeners();
    } else {
        requestAnimationFrame(() => {
            if (isWeChatBrowser()) {
                showWechatBrowserModal();
                setTimeout(() => {
                    showDisclaimerModal();
                }, 1000);
            } else {
                showDisclaimerModal();
            }
        });
    }
}

if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initPage);
} else {
    initPage();
}

// 全局变量存储考试信息
let currentExamInfo = null;
// 全局变量存储当前学生姓名
let currentStudentName = null;

function downloadExam(examId, format) {
    showMessage('生成成绩单中...', 'loading');
    fetch(`/api/exam/${examId}?format=${format}`, {
        headers: {
            'X-Session-ID': sessionId
        }
    })
    .then(response => {
        if (response.ok) {
            // 从响应头中获取文件名
            const contentDisposition = response.headers.get('Content-Disposition');
            let filename = '';
            
            if (contentDisposition) {
                // 解析 filename*=UTF-8''encoded_filename 格式
                const filenameStarMatch = contentDisposition.match(/filename\*\=UTF-8''([^;]+)/);
                if (filenameStarMatch) {
                    try {
                        filename = decodeURIComponent(filenameStarMatch[1]);
                        console.log('从 Content-Disposition 获取文件名:', filename);
                    } catch (e) {
                        console.error('解析文件名失败:', e);
                    }
                }
            }
            
            // 如果解析失败，使用备用方案
            if (!filename) {
                const extension = format === 'xlsx' ? 'xlsx' : 'txt';
                if (currentExamInfo && currentExamInfo.studentname && currentExamInfo.name) {
                    filename = `${currentExamInfo.studentname}-${currentExamInfo.name}.${extension}`;
                } else if (currentStudentName && currentExamInfo && currentExamInfo.name) {
                    filename = `${currentStudentName}-${currentExamInfo.name}.${extension}`;
                } else {
                    filename = `成绩单_${examId}.${extension}`;
                }
                console.log('使用备用文件名:', filename);
            }
            
            return response.blob().then(blob => ({ blob, filename }));
        }
        return response.json().then(data => {
            throw new Error(data.error || '下载失败');
        });
    })
    .then(({ blob, filename }) => {
        const url = window.URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = filename;
        
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        window.URL.revokeObjectURL(url);
        showMessage('下载成功！', 'success');
    })
    .catch(error => {
        if (error.message.includes('没有查询权限')) {
            showMessage(error.message, 'error');
        } else {
            showMessage('下载失败，请稍后重试', 'error');
        }
    });
}

let currentBatchResults = [];

document.addEventListener('DOMContentLoaded', function() {
    const inputTypeRadios = document.querySelectorAll('input[name="inputType"]');
    inputTypeRadios.forEach(radio => {
        radio.addEventListener('change', function() {
            const manualSection = document.getElementById('manualInputSection');
            const rangeSection = document.getElementById('rangeInputSection');
            
            if (this.value === 'manual') {
                manualSection.style.display = 'block';
                rangeSection.style.display = 'none';
            } else {
                manualSection.style.display = 'none';
                rangeSection.style.display = 'block';
            }
        });
    });
});

function clearBatchExamResults() {
    document.getElementById('manualExamIds').value = '';
    document.getElementById('startExamId').value = '';
    document.getElementById('endExamId').value = '';
    document.getElementById('adminBatchResults').innerHTML = '<div style="text-align: center; color: #999; padding: 20px;">查询结果将显示在这里</div>';
    document.getElementById('adminBatchResultArea').style.display = 'none';
    document.getElementById('resultSearch').value = '';
    currentBatchResults = [];
}

function searchBatchResults() {
    const searchTerm = document.getElementById('resultSearch').value.toLowerCase();
    const resultsDiv = document.getElementById('adminBatchResults');
    
    if (!searchTerm) {
        displayAdminBatchResults(currentBatchResults);
        return;
    }
    
    const filtered = currentBatchResults.filter(exam => 
        exam.exam_id.toLowerCase().includes(searchTerm) ||
        exam.exam_name.toLowerCase().includes(searchTerm)
    );
    
    displayAdminBatchResults(filtered);
    
    const statsDiv = document.getElementById('resultStats');
    statsDiv.textContent = `搜索到 ${filtered.length} 个结果（共 ${currentBatchResults.length} 个）`;
}

function displayAdminBatchResults(exams) {
    const resultsDiv = document.getElementById('adminBatchResults');
    
    if (exams.length === 0) {
        resultsDiv.innerHTML = '<div style="text-align: center; color: #999; padding: 20px;">没有找到匹配的考试</div>';
        return;
    }
    
    let html = '<table style="width: 100%; border-collapse: collapse; font-size: 13px;">';
    html += '<thead><tr style="background: #f8f9ff; border-bottom: 2px solid #667eea;">';
    html += '<th style="padding: 10px; text-align: left; border: 1px solid #e0e0e0;">考试 ID</th>';
    html += '<th style="padding: 10px; text-align: left; border: 1px solid #e0e0e0;">考试名称</th>';
    html += '<th style="padding: 10px; text-align: center; border: 1px solid #e0e0e0;">操作</th>';
    html += '</tr></thead><tbody>';
    
    exams.forEach((exam, index) => {
        const rowColor = index % 2 === 0 ? '#ffffff' : '#f8f9ff';
        html += `<tr style="background: ${rowColor};">`;
        html += `<td style="padding: 10px; border: 1px solid #e0e0e0; font-family: monospace;">${exam.exam_id}</td>`;
        html += `<td style="padding: 10px; border: 1px solid #e0e0e0;">${exam.exam_name}</td>`;
        html += `<td style="padding: 10px; text-align: center; border: 1px solid #e0e0e0;">`;
        html += `<button onclick="copyExamId('${exam.exam_id}')" style="padding: 4px 10px; background: #667eea; color: white; border: none; border-radius: 3px; cursor: pointer; font-size: 12px;">复制 ID</button>`;
        html += `</td></tr>`;
    });
    
    html += '</tbody></table>';
    resultsDiv.innerHTML = html;
    
    const statsDiv = document.getElementById('resultStats');
    statsDiv.textContent = `共找到 ${exams.length} 个有效考试`;
}

async function adminBatchCheckExamIds() {
    if (!sessionId) {
        showMessage('请先登录管理员账号', 'error');
        return;
    }
    
    showMessage('开始批量查询...', 'loading');
    
    try {
        const inputType = document.querySelector('input[name="inputType"]:checked').value;
        let examIds = [];
        
        if (inputType === 'manual') {
            const manualIds = document.getElementById('manualExamIds').value.trim();
            if (!manualIds) {
                showMessage('请输入考试 ID', 'error');
                return;
            }
            
            const idLines = manualIds.split('\n');
            for (const line of idLines) {
                const id = line.trim();
                if (id && /^\d{6}$/.test(id)) {
                    examIds.push(id);
                }
            }
            
            if (examIds.length === 0) {
                showMessage('请输入有效的 6 位考试 ID', 'error');
                return;
            }
        } else {
            const startId = document.getElementById('startExamId').value.trim();
            const endId = document.getElementById('endExamId').value.trim();
            
            if (!startId || !endId) {
                showMessage('请输入起始和结束考试 ID', 'error');
                return;
            }
            
            if (!/^\d{6}$/.test(startId) || !/^\d{6}$/.test(endId)) {
                showMessage('考试 ID 应为 6 位数字', 'error');
                return;
            }
            
            const start = parseInt(startId);
            const end = parseInt(endId);
            
            if (start > end) {
                showMessage('起始考试 ID 不能大于结束考试 ID', 'error');
                return;
            }
            
            for (let i = start; i <= end; i++) {
                examIds.push(i.toString().padStart(6, '0'));
            }
        }
        
        console.log(`准备查询 ${examIds.length} 个考试 ID`);
        
        document.getElementById('adminBatchResultArea').style.display = 'block';
        document.getElementById('adminBatchResults').innerHTML = '<div style="text-align: center; color: #667eea; padding: 20px;">🔄 正在查询中...<br><small>已提交 ' + examIds.length + ' 个考试 ID</small></div>';
        
        const response = await fetch('/api/batch-exams-multithread', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-Session-ID': sessionId,
                ...getCsrfTokenHeader()
            },
            body: JSON.stringify({ exam_ids: examIds, ...getCsrfTokenBody() })
        });
        
        console.log('响应状态:', response.status);
        
        const data = await response.json();
        console.log('响应数据:', data);
        
        if (response.ok) {
            currentBatchResults = data.exams;
            displayAdminBatchResults(data.exams);
            showMessage(`查询完成！找到 ${data.exams.length} 个有效考试`, 'success');
        } else {
            console.error('API 返回错误:', data.error);
            showMessage('错误：' + (data.error || '未知错误'), 'error');
        }
    } catch (error) {
        console.error('批量查询异常:', error);
        showMessage('查询失败：' + error.message, 'error');
    }
}

function showBatchQueryLoginModal() {
    openModal('batchQueryLoginModal');
}

function closeBatchQueryLoginModal() {
    hideModal('batchQueryLoginModal');
}

function closeBatchQueryModal() {
    hideModal('batchQueryModal');
}

async function batchQueryLogin() {
    const username = document.getElementById('batchQueryUsername').value.trim();
    const password = document.getElementById('batchQueryPassword').value.trim();

    if (!username || !password) {
        showMessage('请输入云成绩账号和密码', 'error');
        return;
    }

    showMessage('登录中...', 'loading');

    try {
        const response = await fetch('/api/login', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({ username, password })
        });

        const data = await response.json();

        if (response.ok) {
            showMessage('登录成功！', 'success');
            closeBatchQueryLoginModal();
            sessionStorage.setItem('batchQuerySession', data.session_id);
            if (data.csrf_token) {
                sessionStorage.setItem('batchQueryCsrfToken', data.csrf_token);
            }
            showBatchQueryModal();
        } else {
            showMessage(data.error || '登录失败', 'error');
        }
    } catch (error) {
        showMessage('登录失败，请稍后重试', 'error');
    }
}

function showBatchQueryModal() {
    openModal('batchQueryModal');
}

async function executeBatchQuery() {
    const startId = document.getElementById('batchStartExamId').value.trim();
    const endId = document.getElementById('batchEndExamId').value.trim();

    if (!startId || !endId) {
        showMessage('请输入起始和结束考试 ID', 'error');
        return;
    }

    if (!/^\d{6}$/.test(startId) || !/^\d{6}$/.test(endId)) {
        showMessage('考试 ID 应为 6 位数字', 'error');
        return;
    }

    const start = parseInt(startId);
    const end = parseInt(endId);

    if (start > end) {
        showMessage('起始考试 ID 不能大于结束考试 ID', 'error');
        return;
    }

    const idCount = end - start + 1;
    if (idCount > 1000) {
        showMessage('批量查询单次最多支持 1000 个考试 ID', 'error');
        return;
    }

    showMessage('开始批量查询...', 'loading');

    try {
        const examIds = [];
        for (let i = start; i <= end; i++) {
            examIds.push(i.toString().padStart(6, '0'));
        }

        const batchSession = sessionStorage.getItem('batchQuerySession');
        const batchCsrfToken = sessionStorage.getItem('batchQueryCsrfToken');
        const response = await fetch('/api/batch-exams-multithread', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-Session-ID': batchSession,
                ...(batchCsrfToken ? { 'X-CSRF-Token': batchCsrfToken } : {})
            },
            body: JSON.stringify({ exam_ids: examIds, ...(batchCsrfToken ? { csrf_token: batchCsrfToken } : {}) })
        });

        const data = await response.json();

        if (response.ok) {
            closeBatchQueryModal();
            showBatchExamIdResultModal();
            displayBatchExamResults(data.exams);
            showMessage(`查询完成！找到 ${data.exams.length} 个有效考试`, 'success');
        } else {
            showMessage(data.error || '查询失败', 'error');
        }
    } catch (error) {
        showMessage('查询失败：' + error.message, 'error');
    }
}

function showBatchExamIdResultModal() {
    openModal('batchExamIdResultModal');
}

function closeBatchExamIdResultModal() {
    hideModal('batchExamIdResultModal');
}

function displayBatchExamResults(exams) {
    const resultsDiv = document.getElementById('batchExamIdResultContent');
    
    if (exams.length === 0) {
        resultsDiv.innerHTML = '<div style="text-align: center; color: #999; font-size: 14px;">未找到有效考试</div>';
        return;
    }

    let html = `
        <table style="width: 100%; border-collapse: collapse; font-size: 14px;">
            <thead>
                <tr style="background-color: #f8f9ff; border-bottom: 2px solid #667eea;">
                    <th style="padding: 12px; text-align: left; border: 1px solid #e0e0e0; width: 20%; font-weight: 600;">考试 ID</th>
                    <th style="padding: 12px; text-align: left; border: 1px solid #e0e0e0; width: 60%; font-weight: 600;">考试名称</th>
                    <th style="padding: 12px; text-align: center; border: 1px solid #e0e0e0; width: 20%; font-weight: 600;">操作</th>
                </tr>
            </thead>
            <tbody>
    `;

    exams.forEach(function(exam) {
        html += `
            <tr style="border-bottom: 1px solid #e0e0e0; transition: background-color 0.2s;">
                <td style="padding: 12px; border: 1px solid #e0e0e0; font-size: 14px;">${exam.exam_id}</td>
                <td style="padding: 12px; border: 1px solid #e0e0e0; word-break: break-word; font-size: 14px; line-height: 1.4;">${exam.exam_name}</td>
                <td style="padding: 12px; text-align: center; border: 1px solid #e0e0e0;">
                    <button onclick="copyExamId('${exam.exam_id}')" style="padding: 6px 12px; font-size: 12px; font-weight: 500; border-radius: 4px; min-width: 50px; text-align: center; white-space: nowrap;">复制</button>
                </td>
            </tr>
        `;
    });

    html += `
                </tbody>
            </table>
        <div style="margin-top: 20px; text-align: right; font-size: 14px; color: #666; font-weight: 500;">
            总计：${exams.length} 个有效考试
        </div>
    `;

    resultsDiv.innerHTML = html;
}
