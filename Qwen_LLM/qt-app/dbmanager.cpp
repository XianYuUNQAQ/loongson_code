/**
 * dbmanager.cpp - MySQL 数据库管理器实现
 */

#include "dbmanager.h"
#include <QSqlRecord>
#include <QSqlField>
#include <QVariant>
#include <QJsonDocument>
#include <QDebug>

DBManager::DBManager(QObject *parent)
    : QObject(parent)
{
}

DBManager::~DBManager()
{
    disconnect();
}

bool DBManager::connect(const QString &host, int port,
                        const QString &database,
                        const QString &username,
                        const QString &password)
{
    // 如果已连接，先断开
    if (m_db.isOpen()) {
        disconnect();
    }

    // 创建新连接
    m_db = QSqlDatabase::addDatabase("QMYSQL", "qwen_connection");
    m_db.setHostName(host);
    m_db.setPort(port);
    m_db.setDatabaseName(database);
    m_db.setUserName(username);
    m_db.setPassword(password);
    m_database = database;

    if (!m_db.open()) {
        m_lastError = m_db.lastError().text();
        return false;
    }

    return true;
}

void DBManager::disconnect()
{
    if (m_db.isOpen()) {
        m_db.close();
    }
    if (m_db.isValid()) {
        QSqlDatabase::removeDatabase(m_db.connectionName());
    }
}

bool DBManager::isConnected() const
{
    return m_db.isOpen();
}

QString DBManager::lastError() const
{
    return m_lastError;
}

QString DBManager::queryToText(const QString &sql, const QString &format)
{
    QSqlQuery query(m_db);
    if (!query.exec(sql)) {
        m_lastError = query.lastError().text();
        return QString("查询错误: %1\nSQL: %2").arg(m_lastError).arg(sql);
    }

    if (format == "json") {
        QJsonArray arr = queryToJsonArray(query);
        return QJsonDocument(arr).toJson(QJsonDocument::Compact);
    }

    return queryToTableText(query);
}

QJsonArray DBManager::queryToJson(const QString &sql)
{
    QSqlQuery query(m_db);
    if (!query.exec(sql)) {
        m_lastError = query.lastError().text();
        return QJsonArray();
    }
    return queryToJsonArray(query);
}

QStringList DBManager::getTableNames()
{
    QStringList tables;
    QSqlQuery query(m_db);
    query.exec("SHOW TABLES");

    while (query.next()) {
        tables << query.value(0).toString();
    }
    return tables;
}

QString DBManager::getTableSchema(const QString &tableName)
{
    QString sql = QString("DESCRIBE `%1`").arg(tableName);
    QSqlQuery query(m_db);
    if (!query.exec(sql)) {
        return QString("无法获取表结构: %1").arg(query.lastError().text());
    }

    QString result = QString("表 %1 结构:\n").arg(tableName);
    result += QString("%-20s %-15s %-5s %-10s\n")
                  .arg("字段名").arg("类型").arg("空").arg("键");
    result += "--------------------------------------------\n";

    while (query.next()) {
        result += QString("%-20s %-15s %-5s %-10s\n")
                      .arg(query.value(0).toString())
                      .arg(query.value(1).toString())
                      .arg(query.value(2).toString())
                      .arg(query.value(3).toString());
    }
    return result;
}

QString DBManager::getTableSample(const QString &tableName, int limit)
{
    QString sql = QString("SELECT * FROM `%1` LIMIT %2").arg(tableName).arg(limit);
    return queryToText(sql);
}

QString DBManager::getBusinessSummary()
{
    QString result;
    result += "========== 业务数据摘要 ==========\n\n";

    // 用户统计
    QSqlQuery query(m_db);
    query.exec("SELECT COUNT(*) FROM users");
    if (query.next()) {
        result += QString("用户总数: %1\n").arg(query.value(0).toInt());
    }

    // 产品统计
    query.exec("SELECT COUNT(*), SUM(stock_qty) FROM products");
    if (query.next()) {
        result += QString("产品种类: %1, 总库存: %2\n")
                      .arg(query.value(0).toInt())
                      .arg(query.value(1).toInt());
    }

    // 订单统计
    query.exec("SELECT COUNT(*), "
               "SUM(CASE WHEN status='completed' THEN 1 ELSE 0 END), "
               "SUM(CASE WHEN status='pending' THEN 1 ELSE 0 END), "
               "SUM(CASE WHEN status='cancelled' THEN 1 ELSE 0 END) "
               "FROM sales_orders");
    if (query.next()) {
        result += QString("订单总数: %1 (已完成: %2, 待处理: %3, 已取消: %4)\n")
                      .arg(query.value(0).toInt())
                      .arg(query.value(1).toInt())
                      .arg(query.value(2).toInt())
                      .arg(query.value(3).toInt());
    }

    // 销售额统计
    query.exec("SELECT SUM(total_amount), AVG(total_amount), MAX(total_amount) "
               "FROM sales_orders WHERE status='completed'");
    if (query.next()) {
        result += QString("已完成订单总销售额: ¥%1\n")
                      .arg(query.value(0).toDouble(), 0, 'f', 2);
        result += QString("平均订单金额: ¥%1\n")
                      .arg(query.value(1).toDouble(), 0, 'f', 2);
        result += QString("最大订单金额: ¥%1\n")
                      .arg(query.value(2).toDouble(), 0, 'f', 2);
    }

    // 产品销量排行
    result += "\n--- 产品销量排行 (已完成订单) ---\n";
    query.exec(
        "SELECT p.product_name, COUNT(o.id) as order_count, "
        "SUM(o.quantity) as total_qty, SUM(o.total_amount) as total_revenue "
        "FROM sales_orders o "
        "JOIN products p ON o.product_id = p.id "
        "WHERE o.status = 'completed' "
        "GROUP BY p.product_name "
        "ORDER BY total_revenue DESC");

    result += QString("%-25s %-8s %-8s %-15s\n")
                  .arg("产品名称").arg("订单数").arg("总销量").arg("总营收");
    result += "----------------------------------------------------------\n";

    while (query.next()) {
        result += QString("%-25s %-8d %-8d ¥%-14.2f\n")
                      .arg(query.value(0).toString())
                      .arg(query.value(1).toInt())
                      .arg(query.value(2).toInt())
                      .arg(query.value(3).toDouble(), 0, 'f', 2);
    }

    return result;
}

QString DBManager::queryByKeywords(const QString &userQuestion)
{
    QString q = userQuestion.toLower();

    // 关键词路由: 根据用户问题中的关键词选择查询
    // 销售/订单/收入/金额/营收 -> 查询销售数据
    if (q.contains("销售") || q.contains("订单") || q.contains("收入") ||
        q.contains("金额") || q.contains("营收") || q.contains("收入") ||
        q.contains("排行") || q.contains("排名")) {

        // 查询销售详情
        QString sql =
            "SELECT o.order_no, u.real_name AS customer, p.product_name, "
            "o.quantity, o.unit_price, o.total_amount, "
            "DATE(o.order_date) AS order_date, o.status "
            "FROM sales_orders o "
            "JOIN users u ON o.user_id = u.id "
            "JOIN products p ON o.product_id = p.id "
            "ORDER BY o.order_date DESC "
            "LIMIT 20";

        return getBusinessSummary() + "\n\n--- 近期订单明细 ---\n" + queryToText(sql);
    }

    // 产品/库存/商品 -> 查询产品数据
    if (q.contains("产品") || q.contains("库存") || q.contains("商品") ||
        q.contains("价格") || q.contains("price")) {
        return "--- 产品库存信息 ---\n" + queryToText("SELECT * FROM products ORDER BY unit_price DESC");
    }

    // 用户/客户 -> 查询用户数据
    if (q.contains("用户") || q.contains("客户") || q.contains("会员")) {
        return "--- 用户信息 ---\n" + queryToText("SELECT id, username, real_name, phone, email, register_date, status FROM users");
    }

    // 默认: 返回业务摘要
    return getBusinessSummary();
}

QString DBManager::queryToTableText(QSqlQuery &query)
{
    if (!query.isActive()) {
        return "查询未执行或已关闭";
    }

    QSqlRecord record = query.record();
    int colCount = record.count();

    if (colCount == 0) {
        return "查询无结果";
    }

    // 构建表头
    QString result;
    QStringList headers;
    QList<int> colWidths;

    for (int i = 0; i < colCount; ++i) {
        headers << record.fieldName(i);
        colWidths << qMax(record.fieldName(i).length() * 2 + 2, 10);
    }

    // 打印表头
    for (int i = 0; i < colCount; ++i) {
        result += headers[i].leftJustified(colWidths[i]);
    }
    result += "\n";

    // 分隔线
    for (int i = 0; i < colCount; ++i) {
        result += QString("-").repeated(colWidths[i]);
    }
    result += "\n";

    // 打印数据行
    int rowCount = 0;
    while (query.next()) {
        for (int i = 0; i < colCount; ++i) {
            QString val = query.value(i).toString();
            if (val.length() > colWidths[i] - 2) {
                val = val.left(colWidths[i] - 5) + "...";
            }
            result += val.leftJustified(colWidths[i]);
        }
        result += "\n";
        rowCount++;
    }

    result += QString("\n(共 %1 行)\n").arg(rowCount);
    return result;
}

QJsonArray DBManager::queryToJsonArray(QSqlQuery &query)
{
    QJsonArray rows;
    QSqlRecord record = query.record();
    int colCount = record.count();

    while (query.next()) {
        QJsonObject row;
        for (int i = 0; i < colCount; ++i) {
            row[record.fieldName(i)] = QJsonValue::fromVariant(query.value(i));
        }
        rows.append(row);
    }
    return rows;
}
