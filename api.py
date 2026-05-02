import requests
import logging

# 配置日志
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

# 移除控制台输出，减少日志量
# 生产环境中可以添加文件处理器
# file_handler = RotatingFileHandler('logs/api.log', maxBytes=1048576, backupCount=5)
# file_handler.setLevel(logging.INFO)
# logger.addHandler(file_handler)


class YunchengjiAPI:
    def __init__(self,session_id):
        # URL
        self.login_url_1 = "https://www.yunchengji.net/app/login?j_username={}&j_password={}"
        self.login_url_2 = "https://www.yunchengji.net/app/student/login"
        self.user_info_url = "https://www.yunchengji.net/app/student/user/index"
        self.index_url = "https://www.yunchengji.net/app/student/index"
        self.total_url = "https://www.yunchengji.net/app/student/cj/report-total?seid={}"
        self.subject_list_url = "https://www.yunchengji.net/app/student/cj/subject-list?seid={}"
        self.subject_url = "https://www.yunchengji.net/app/student/cj/report-subject?seid={}&subjectid={}"
        self.question_list_url = "https://www.yunchengji.net/app/student/cj/question-list?seid={}&subjectid={}"
        self.logout_url_1 = "https://www.yunchengji.net/app/logout"
        self.logout_url_2 = "https://www.yunchengji.net/app/student/session/sessionout"
        # Headers
        self.user_agent_1 = "ycj/5.7.0(Android;12)<okhttp>(<okhttp/3.10.0>)<brand_HONOR,model_SDY-AN00,maker_HONOR,device_Sandy>"
        self.user_agent_2 = "Mozilla/5.0 (Linux; Android 12; SDY-AN00 Build/V417IR; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/89.0.4389.72 MQQBrowser/6.2 TBS/046295 Mobile Safari/537.36"
        self.cookies = "SESSIONID={}"
        # sessionID
        self.session_id = session_id

    def login(self,username,password):
        """
        登录系统
        :param username: 用户名
        :param password: 密码
        :return: None
        """
        headers1 = {
            'User-Agent': self.user_agent_1,
            'Accept-Encoding': "gzip",
            'content-length': "0",
            'Cookie': self.cookies.format(self.session_id)
        }
        response1 = requests.post(self.login_url_1.format(username,password), headers=headers1, allow_redirects=False)
        self.session_id = response1.cookies.get("SESSIONID")
        headers2 = {
            'User-Agent': self.user_agent_1,
            'Accept-Encoding': "gzip",
            'Cookie': self.cookies.format(self.session_id)
        }
        response2 = requests.get(self.login_url_2, headers=headers2)
        result = response2.json()['result']
        if result == 'sessionout':
            return -1
        return 0

    def get_user_info(self):
        """
        获取用户信息
        :return: userinfo dict containing schoolname, childname, etc.
        """
        headers = {
            'User-Agent': self.user_agent_1,
            'Accept-Encoding': "gzip",
            'content-length': "0",
            'Cookie': self.cookies.format(self.session_id)
        }
        response = requests.post(self.user_info_url, headers=headers)
        result = response.json()['desc']
        return result

    def get_exam_list(self):
        """
        获取考试列表
        :return:exams
        """
        headers = {
            'User-Agent': self.user_agent_1,
            'Accept-Encoding': "gzip",
            'httpcache': "index",
            'content-length': "0",
            'Cookie': self.cookies.format(self.session_id)
        }
        response = requests.post(self.index_url, headers=headers)
        logger.info(f'get_exam_list 响应状态码: {response.status_code}')
        logger.info(f'get_exam_list 响应内容: {response.text[:500]}...')
        
        if response.json()['result'] == 'sessionout':
            print('用户名或密码错误')
            return -1
        
        result = response.json()['desc']['selist']
        logger.info(f'get_exam_list 返回考试数量: {len(result)}')
        logger.info(f'get_exam_list 第一个考试数据: {result[0] if result else "无数据"}')
        return result

    def get_exam_detail_total(self,exam_id):
        """
        获取考试详情
        :param exam_id: 考试id
        :return: exam_detail
        """
        url = self.total_url.format(exam_id)
        logger.info(f'请求考试详情URL: {url}')
        logger.info(f'考试ID: {exam_id}, 类型: {type(exam_id)}')
        
        headers = {
            'User-Agent': self.user_agent_2,
            'Accept': "application/json, text/plain, */*",
            'pragma': "no-cache",
            'cache-control': "no-cache",
            'x-requested-with': "com.wish.ycj",
            'sec-fetch-site': "same-origin",
            'sec-fetch-mode': "cors",
            'sec-fetch-dest': "empty",
            'referer': "https://www.yunchengji.net/app/student/report/html/report.html",
            'accept-language': "zh-CN,zh;q=0.9,en-US;q=0.8,en;q=0.7",
            'Cookie': self.cookies.format(self.session_id)
        }
        response = requests.get(url, headers=headers)
        logger.info(f'响应状态码: {response.status_code}')
        logger.info(f'响应内容: {response.text[:200]}...')
        result = response.json()['desc']
        logger.info(f'结果类型: {type(result)}')
        return result

    def get_subject_list(self,exam_id):
        """
        获取科目列表
        :param exam_id: 考试id
        :return: subject_list
        """
        headers = {
            'User-Agent': self.user_agent_2,
            'Accept': "application/json, text/plain, */*",
            'Accept-Encoding': "gzip, deflate",
            'pragma': "no-cache",
            'cache-control': "no-cache",
            'x-requested-with': "com.wish.ycj",
            'sec-fetch-site': "same-origin",
            'sec-fetch-mode': "cors",
            'sec-fetch-dest': "empty",
            'referer': "https://www.yunchengji.net/app/student/report/html/report.html",
            'accept-language': "zh-TW,zh-CN;q=0.9,zh;q=0.8,en-US;q=0.7,en;q=0.6",
            'Cookie': self.cookies.format(self.session_id)
        }
        response = requests.get(self.subject_list_url.format(exam_id), headers=headers)
        result = response.json()['desc']
        return result

    def get_exam_detail_subject(self,exam_id,subject_id):
        """
        获取单科数据
        :param exam_id: 考试id
        :param subject_id: 科目id
        :return:单科数据
        """
        headers = {
            'User-Agent': self.user_agent_2,
            'Accept': "application/json, text/plain, */*",
            'Accept-Encoding': "gzip, deflate",
            'pragma': "no-cache",
            'cache-control': "no-cache",
            'x-requested-with': "com.wish.ycj",
            'sec-fetch-site': "same-origin",
            'sec-fetch-mode': "cors",
            'sec-fetch-dest': "empty",
            'referer': "https://www.yunchengji.net/app/student/report/html/report.html",
            'accept-language': "zh-TW,zh-CN;q=0.9,zh;q=0.8,en-US;q=0.7,en;q=0.6",
            'Cookie': self.cookies.format(self.session_id)
        }
        response = requests.get(self.subject_url.format(exam_id,subject_id), headers=headers)
        result = response.json()['desc']
        return result

    def get_exam_detail_subject_questions(self,exam_id,subject_id):
        """
        获取单科小分
        :param exam_id:考试id
        :param subject_id:科目id
        :return:单科小分数据
        """
        headers = {
            'User-Agent': self.user_agent_2,
            'Accept': "application/json, text/plain, */*",
            'Accept-Encoding': "gzip, deflate",
            'pragma': "no-cache",
            'cache-control': "no-cache",
            'x-requested-with': "com.wish.ycj",
            'sec-fetch-site': "same-origin",
            'sec-fetch-mode': "cors",
            'sec-fetch-dest': "empty",
            'referer': "https://www.yunchengji.net/app/student/report/html/sub-analysis.html",
            'accept-language': "zh-TW,zh-CN;q=0.9,zh;q=0.8,en-US;q=0.7,en;q=0.6",
            'Cookie': self.cookies.format(self.session_id)
        }
        response = requests.get(self.question_list_url.format(exam_id,subject_id), headers=headers)
        result = response.json()['desc']['questions']
        return result

    def logout(self):
        """
        登出
        :return: session_id
        """
        headers1 = {
            'User-Agent': self.user_agent_1,
            'Accept-Encoding': "gzip",
            'content-length': "0",
            'Cookie': self.cookies.format(self.session_id)
        }
        requests.post(self.logout_url_1, headers=headers1)
        headers2 = {
            'User-Agent': self.user_agent_1,
            'Accept-Encoding': "gzip"
        }
        response = requests.get(self.logout_url_2, headers=headers2)
        return response.cookies.get('SESSIONID')
