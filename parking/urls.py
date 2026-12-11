"""parking 应用路由。"""

from django.urls import path

from parking import views

app_name = "parking"

urlpatterns = [
    # 认证
    path("login/", views.login_view, name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("captcha/", views.captcha_view, name="captcha"),
    # 页面
    path("", views.dashboard_page, name="dashboard"),
    path("vehicles/", views.vehicles_page, name="vehicles"),
    path("monthly-cards/", views.monthly_cards_page, name="monthly_cards"),
    path("entry/", views.entry_page, name="entry"),
    path("exit/", views.exit_page, name="exit"),
    path("records/", views.records_page, name="records"),
    path("anomalies/", views.anomalies_page, name="anomalies"),
    path("logs/", views.logs_page, name="logs"),
    path("settings/", views.settings_page, name="settings"),
    # 车辆接口
    path("api/vehicles/", views.api_vehicle_list, name="api_vehicles"),
    path("api/vehicles/save/", views.api_vehicle_save, name="api_vehicle_save"),
    path("api/vehicles/<int:pk>/delete/", views.api_vehicle_delete, name="api_vehicle_delete"),
    # 月卡接口
    path("api/monthly-cards/", views.api_card_list, name="api_cards"),
    path("api/monthly-cards/save/", views.api_card_save, name="api_card_save"),
    path("api/monthly-cards/<int:pk>/delete/", views.api_card_delete, name="api_card_delete"),
    path("api/monthly-cards/import/", views.api_card_import, name="api_card_import"),
    path("api/monthly-cards/template/", views.build_monthly_card_template, name="api_card_template"),
    # 进出场接口
    path("api/parking/entry/", views.api_entry, name="api_entry"),
    path("api/parking/exit/", views.api_exit, name="api_exit"),
    path("api/parking/exit/settle/", views.api_exit_settle, name="api_exit_settle"),
    path("api/engine/status/", views.api_engine_status, name="api_engine_status"),
    # 记录
    path("api/records/", views.api_record_list, name="api_records"),
    path("records/export/", views.records_export, name="records_export"),
    # 看板
    path("api/dashboard/", views.api_dashboard, name="api_dashboard"),
    # 异常
    path("api/anomalies/", views.api_anomaly_list, name="api_anomalies"),
    path("api/anomalies/<int:pk>/handle/", views.api_anomaly_handle, name="api_anomaly_handle"),
    # 设置
    path("api/billing-rule/update/", views.api_rule_update, name="api_rule_update"),
    path("api/lot/update/", views.api_lot_update, name="api_lot_update"),
    # 日志
    path("api/logs/", views.api_log_list, name="api_logs"),
]
