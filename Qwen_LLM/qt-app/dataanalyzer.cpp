/**
 * dataanalyzer.cpp - 数据分析引擎实现
 *
 * 编排 MySQL 数据查询与 LLM 推理的完整流程。
 */

#include "dataanalyzer.h"
#include <QJsonArray>
#include <QJsonObject>

DataAnalyzer::DataAnalyzer(QObject *parent)
    : QObject(parent)
    , m_llmClient(new LLMClient(this))
    , m_dbManager(new DBManager(this))
    , m_analyzing(false)
{
    // 连接 LLM 客户端信号
    connect(m_llmClient, &LLMClient::streamChunk,
            this, &DataAnalyzer::onStreamChunk);
    connect(m_llmClient, &LLMClient::streamFinished,
            this, &DataAnalyzer::onStreamFinished);
    connect(m_llmClient, &LLMClient::errorOccurred,
            this, &DataAnalyzer::onLlmError);
    connect(m_llmClient, &LLMClient::healthResult,
            this, &DataAnalyzer::onHealthResult);
}

DataAnalyzer::~DataAnalyzer()
{
}

bool DataAnalyzer::initialize(const QString &dbHost, int dbPort,
                              const QString &dbName, const QString &dbUser,
                              const QString &dbPass,
                              const QString &llmHost, int llmPort,
                              const QString &model, const QString &systemPrompt,
                              float temp, float topP, int maxTokens)
{
    m_systemPrompt = systemPrompt;

    // 连接 MySQL
    bool dbOk = m_dbManager->connect(dbHost, dbPort, dbName, dbUser, dbPass);
    if (!dbOk) {
        emit errorOccurred(QString("数据库连接失败: %1").arg(m_dbManager->lastError()));
    }

    // 配置 LLM 客户端
    m_llmClient->setServer(llmHost, llmPort);
    m_llmClient->setModel(model);
    m_llmClient->setParams(temp, topP, maxTokens);

    return dbOk;
}

void DataAnalyzer::analyze(const QString &userQuestion)
{
    if (m_analyzing) {
        emit errorOccurred("正在分析中，请等待当前分析完成");
        return;
    }

    if (!m_dbManager->isConnected()) {
        emit errorOccurred("数据库未连接，无法分析");
        return;
    }

    m_analyzing = true;

    // 1. 根据用户问题查询相关数据库数据
    QString dataContext = m_dbManager->queryByKeywords(userQuestion);

    // 通知 UI 展示查询到的数据
    emit analysisStarted(dataContext);

    // 2. 构造完整 prompt
    QString prompt = buildPrompt(userQuestion, dataContext);

    // 3. 发送给 LLM (流式)
    m_llmClient->sendSimpleChat(m_systemPrompt, prompt, true);
}

void DataAnalyzer::chat(const QString &userMessage)
{
    if (m_analyzing) {
        emit errorOccurred("正在分析中，请等待当前分析完成");
        return;
    }

    m_analyzing = true;
    m_llmClient->sendSimpleChat(m_systemPrompt, userMessage, true);
}

QString DataAnalyzer::loadSummary()
{
    if (!m_dbManager->isConnected()) {
        return "数据库未连接";
    }
    return m_dbManager->getBusinessSummary();
}

void DataAnalyzer::cancel()
{
    m_analyzing = false;
    m_llmClient->cancel();
}

void DataAnalyzer::checkHealth()
{
    bool dbOk = m_dbManager->isConnected();
    m_llmClient->healthCheck();
    // LLM 结果通过 onHealthResult 返回
    // 暂时先发出 db 状态
    if (!dbOk) {
        emit healthResult(false, false);
    }
}

bool DataAnalyzer::isDbConnected() const
{
    return m_dbManager->isConnected();
}

bool DataAnalyzer::isLlmReady() const
{
    return m_llmClient != nullptr;
}

QString DataAnalyzer::buildPrompt(const QString &userQuestion, const QString &dataContext)
{
    QString prompt;
    prompt += "以下是数据库中的业务数据:\n\n";
    prompt += dataContext;
    prompt += "\n\n请基于以上数据回答用户的问题。";
    prompt += "\n\n用户问题: ";
    prompt += userQuestion;
    return prompt;
}

void DataAnalyzer::onStreamChunk(const QString &chunk)
{
    emit analysisChunk(chunk);
}

void DataAnalyzer::onStreamFinished()
{
    m_analyzing = false;
    emit analysisFinished();
}

void DataAnalyzer::onLlmError(const QString &msg)
{
    m_analyzing = false;
    emit errorOccurred(QString("LLM错误: %1").arg(msg));
}

void DataAnalyzer::onHealthResult(bool llmOk)
{
    bool dbOk = m_dbManager->isConnected();
    emit healthResult(dbOk, llmOk);
}
