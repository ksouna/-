"""项目初始化：用 PyMySQL 代替 mysqlclient，避免 Windows 上编译 C 扩展。"""

import pymysql

pymysql.install_as_MySQLdb()
