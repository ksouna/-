"""模板上下文：把当前用户角色注入所有模板，用于控制菜单显示。"""


def current_user_info(request):
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return {"current_profile": None, "is_admin": False, "role_label": ""}

    profile = getattr(user, "profile", None)
    if profile is None:
        # 老数据没有 profile 时兜底，不报错
        from parking.models import UserProfile

        profile = UserProfile.objects.create(
            user=user,
            role=UserProfile.ROLE_ADMIN if user.is_superuser else UserProfile.ROLE_CASHIER,
        )
    return {
        "current_profile": profile,
        "is_admin": profile.is_admin,
        "role_label": profile.get_role_display(),
    }
