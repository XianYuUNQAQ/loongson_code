/**
 * dbmanager.h - MySQL 数据库管理器
 *
 * 封装 Qt Sql 模块，提供数据库连接管理和查询功能。
 * 将查询结果格式化为文本，供 LLM 作为上下文分析。
 */

#ifndef DBMANAGER_H
#define DBMANAGER_H

#include <QObject>
#include <QString>
#include <QSqlDatabase>
#include <QSqlQuery>
#include <QSqlError>
#include <QJsonArray>
#include <QJsonObject>

class DBManager : public QObject
{
    Q_OBJECT

public:
    explicit DBManager(QObject *parent = nullptr);
    ~DBManager();

    // 连接数据库
    bool connect(const QString &host, int port,
                 const QString &database,
                 const QString &username,
                 const QString &password);
    void disconnect();
    bool isConnected() const;
    QString lastError() const;

    // 执行查询，返回格式化文本结果
    // format: "table"=表格格式, "json"=JSON格式, "summary"=摘要格式
    QString queryToText(const QString &sql, const QString &format = "table");

    // 执行查询，返回 JSON 数组
    QJsonArray queryToJson(const QString &sql);

    // 获取所有表名
    QStringList getTableNames();

    // 获取表结构 (列名和类型)
    QString getTableSchema(const QString &tableName);

    // 获取表的示例数据 (前N行)
    QString getTableSample(const QString &tableName, int limit = 10);

    // 获取业务数据摘要 (所有表的统计信息)
    QString getBusinessSummary();

    // 根据用户问题智能选择查询
    // 返回相关的数据文本
    QString queryByKeywords(const QString &userQuestion);

private:
    QSqlDatabase m_db;
    QString m_lastError;
    QString m_database;

    // 将 QSqlQuery 结果转为表格文本
    QString queryToTableText(QSqlQuery &query);

    // 将 QSqlQuery 结果转为 JSON
    QJsonArray queryToJsonArray(QSqlQuery &query);
};

#endif // DBMANAGER_H
