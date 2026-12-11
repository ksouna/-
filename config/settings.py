"""
智慧停车管理系统 —— Django 配置文件

运行方式：
    python manage.py runserver 127.0.0.1:8003
访问地址：
    http://127.0.0.1:8003/
说明：
    必须使用 127.0.0.1 访问，浏览器才允许调用摄像头（localhost 也可以）。
"""

from pathlib import Path

# 项目根目录（smart_parking/）
BASE_DIR = Path(__file__).resolve().parent.parent

# 演示项目，密钥直接写在配置里；正式部署请改为环境变量读取
SECRET_KEY = "django-insecure-smart-parking-2026-demo-key"

DEBUG = True

# 只允许本机访问（摄像头权限需要 127.0.0.1 / localhost）
ALLOWED_HOSTS = ["127.0.0.1", "localhost"]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "parking",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    # 登录校验中间件：未登录访问业务页面统一跳转登录页（白名单除外）
    "parking.middleware.LoginRequiredMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                # 把当前登录用户的角色注入模板，方便控制菜单与按钮
                "parking.context_processors.current_user_info",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# MySQL 8.0 数据库（config/__init__.py 中已用 PyMySQL 替换默认驱动）
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.mysql",
        "NAME": "smart_parking",
        "USER": "root",
        "PASSWORD": "123456",
        "HOST": "127.0.0.1",
        "PORT": "3306",
        "OPTIONS": {
            "charset": "utf8mb4",
            "init_command": "SET sql_mode='STRICT_TRANS_TABLES'",
        },
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 6}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# 中文与时区（USE_TZ=False，数据库里存的是本地时间，便于按自然日统计）
LANGUAGE_CODE = "zh-hans"
TIME_ZONE = "Asia/Shanghai"
USE_I18N = True
USE_TZ = False

# 静态文件：Bootstrap 5 / ECharts 已经下载到 static/vendor，断网也能用
STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

# 上传的图片（车辆照片、抓拍图、Excel）
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# 认证相关
LOGIN_URL = "/login/"
LOGIN_REDIRECT_URL = "/"
SESSION_COOKIE_AGE = 8 * 60 * 60  # 8 小时后会话过期

# ---------------- 业务参数（识别阈值、计费等集中在这里，视图里不写死） ----------------
# 车牌识别置信度低于该值视为"低置信"，需要人工确认
PLATE_RECOGNIZE_THRESHOLD = 0.80
# 同一车牌多久之内重复请求视为幂等（秒）
ENTRY_IDEMPOTENT_SECONDS = 60
# 在场超过多少小时视为"超时未出场"并生成异常
OVERDUE_HOURS = 24
# 演示用：默认车场名称（首次初始化数据时使用）
DEFAULT_LOT_NAME = "校园中心停车场"
DEFAULT_LOT_TOTAL_SPACES = 80
DEFAULT_LOT_ADDRESS = "教学楼 A 座南侧"
