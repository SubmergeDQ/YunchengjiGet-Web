"""
加密工具模块
使用 AES 对称加密算法，用于密码和兑换码的加密存储
"""
import os
import base64
import json
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC


class CryptoManager:
    def __init__(self, key_file='data/.crypto_key'):
        """
        初始化管理器
        :param key_file: 密钥文件路径
        """
        self.key_file = key_file
        self.fernet = None
        self._init_key()
    
    def _init_key(self):
        """
        初始化密钥，如果不存在则生成新密钥
        """
        if not os.path.exists(self.key_file):
            self._generate_key()
        
        with open(self.key_file, 'rb') as f:
            key = f.read()
        
        self.fernet = Fernet(key)
    
    def _generate_key(self):
        """
        生成新的加密密钥并保存到文件
        """
        import secrets
        
        password = secrets.token_urlsafe(32)
        
        salt = secrets.token_bytes(16)
        
        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=32,
            salt=salt,
            iterations=100000,
        )
        
        key = base64.urlsafe_b64encode(kdf.derive(password.encode()))
        
        os.makedirs(os.path.dirname(self.key_file), exist_ok=True)
        with open(self.key_file, 'wb') as f:
            f.write(key)
    
    def encrypt(self, plaintext):
        """
        加密明文数据
        :param plaintext: 明文字符串
        :return: 加密后的字符串
        """
        if not plaintext:
            return plaintext
        
        encrypted = self.fernet.encrypt(plaintext.encode('utf-8'))
        return base64.urlsafe_b64encode(encrypted).decode('utf-8')
    
    def decrypt(self, ciphertext):
        """
        解密加密数据
        :param ciphertext: 加密后的字符串
        :return: 解密后的明文
        """
        if not ciphertext:
            return ciphertext
        
        try:
            decoded = base64.urlsafe_b64decode(ciphertext.encode('utf-8'))
            decrypted = self.fernet.decrypt(decoded)
            return decrypted.decode('utf-8')
        except Exception:
            return ciphertext
    
    def is_encrypted(self, text):
        """
        判断文本是否已加密
        :param text: 待判断的文本
        :return: True/False
        """
        if not text:
            return False
        
        try:
            decoded = base64.urlsafe_b64decode(text.encode('utf-8'))
            self.fernet.decrypt(decoded)
            return True
        except Exception:
            return False


crypto_manager = CryptoManager()
