/**
 * dataanalyzer.h - 数据分析引擎
 *
 * 核心编排器: 接收用户问题 -> 查询MySQL数据 -> 构造Prompt -> 调用LLM -> 返回分析结果
 *
 * 工作流程:
 *   1. 用户提问 (如 "本月销售额最高的产品是什么?")
 *   2. DataAnalyzer 根据关键词从 MySQL 查询相关数据
 *   3. 将数据格式化为上下文文本
 *   4. 构造 system prompt + data context + user question
 *   5. 发送给 LLMClient (llama-server)
 *   6. 流式返回分析结果
 */

#ifndef DATAANALYZER_H
#define DATAANALYZER_H

#include <QObject>
#include <QString>
#include "llmclient.h"
#include "dbmanager.h"

class DataAnalyzer : public QObject
{
    Q_OBJECT

public:
    explicit DataAnalyzer(QObject *parent = nullptr);
    ~DataAnalyzer();

    // 初始化: 连接数据库 + 配置LLM客户端
    bool initialize(const QString &dbHost, int dbPort,
                    const QString &dbName, const QString &dbUser, const QString &dbPass,
                    const QString &llmHost, int llmPort,
                    const QString &model, const QString &systemPrompt,
                    float temp, float topP, int maxTokens);

    // 分析用户问题 (核心方法)
    // 自动查询相关数据库数据，构造prompt，调用LLM
    void analyze(const QString &userQuestion);

    // 直接对话 (不查询数据库)
    void chat(const QString &userMessage);

    // 加载业务数据摘要 (用于展示)
    QString loadSummary();

    // 取消当前分析
    void cancel();

    // 健康检查
    void checkHealth();

    bool isDbConnected() const;
    bool isLlmReady() const;

signals:
    // 分析开始 (携带查询到的数据上下文)
    void analysisStarted(const QString &dataContext);

    // 流式输出: 每收到一个文本片段
    void analysisChunk(const QString &chunk);

    // 分析完成
    void analysisFinished();

    // 错误
    void errorOccurred(const QString &errorMsg);

    // 健康检查结果
    void healthResult(bool dbOk, bool llmOk);

private slots:
    void onStreamChunk(const QString &chunk);
    void onStreamFinished();
    void onLlmError(const QString &msg);
    void onHealthResult(bool llmOk);

private:
    LLMClient *m_llmClient;
    DBManager *m_dbManager;
    QString m_systemPrompt;
    bool m_analyzing;

    // 构造完整的 prompt (含数据上下文)
    QString buildPrompt(const QString &userQuestion, const QString &dataContext);
};

#endif // DATAANALYZER_H
