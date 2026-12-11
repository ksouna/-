"""登录校验中间件：未登录访问业务页面统一跳转登录页。"""

from django.conf import settings
from django.shortcuts import redirect
from django.urls import reverse

# 不需要登录就能访问的路径前缀（登录页、验证码接口、静态资源、上传的图片）
WHITE_LIST_PREFIX = (
    settings.STATIC_URL,
    settings.MEDIA_URL,
    "/login/",
    "/captcha/",
    "/favicon.ico",
)


class LoginRequiredMiddleware:
    """放在 AuthenticationMiddleware 之后，request.user 已经可用。"""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path_info
        if not request.user.is_authenticated and not path.startswith(WHITE_LIST_PREFIX):
            login_url = reverse("parking:login")
            return redirect(f"{login_url}?next={path}")
        return self.get_response(request)
