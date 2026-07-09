/**
 * llmclient.cpp - LLM HTTP 客户端实现
 *
 * 通过 HTTP POST 调用 llama-server 的 /v1/chat/completions 端点。
 * 支持流式输出 (Server-Sent Events)，逐字返回生成内容。
 */

#include "llmclient.h"
#include <QNetworkRequest>
#include <QJsonDocument>
#include <QUrl>
#include <QTimer>

LLMClient::LLMClient(QObject *parent)
    : QObject(parent)
    , m_manager(new QNetworkAccessManager(this))
    , m_currentReply(nullptr)
    , m_host("127.0.0.1")
    , m_port(8080)
    , m_model("Qwen2.5-0.5B-Instruct")
    , m_temperature(0.7)
    , m_topP(0.8)
    , m_maxTokens(1024)
{
}

LLMClient::~LLMClient()
{
    cancel();
}

void LLMClient::setServer(const QString &host, int port)
{
    m_host = host;
    m_port = port;
}

void LLMClient::setModel(const QString &model)
{
    m_model = model;
}

void LLMClient::setParams(float temperature, float topP, int maxTokens)
{
    m_temperature = temperature;
    m_topP = topP;
    m_maxTokens = maxTokens;
}

QJsonObject LLMClient::buildRequestBody(const QJsonArray &messages, bool stream)
{
    QJsonObject body;
    body["model"] = m_model;
    body["messages"] = messages;
    body["stream"] = stream;
    body["temperature"] = m_temperature;
    body["top_p"] = m_topP;
    body["max_tokens"] = m_maxTokens;
    return body;
}

void LLMClient::sendChat(const QJsonArray &messages, bool stream)
{
    cancel();  // 取消之前的请求

    QUrl url;
    url.setScheme("http");
    url.setHost(m_host);
    url.setPort(m_port);
    url.setPath("/v1/chat/completions");

    QNetworkRequest request(url);
    request.setHeader(QNetworkRequest::ContentTypeHeader, "application/json");

    QJsonObject body = buildRequestBody(messages, stream);
    QByteArray data = QJsonDocument(body).toJson(QJsonDocument::Compact);

    m_streamBuffer.clear();

    m_currentReply = m_manager->post(request, data);

    connect(m_currentReply, &QIODevice::readyRead,
            this, &LLMClient::onReplyReadyRead);
    connect(m_currentReply, &QNetworkReply::finished,
            this, &LLMClient::onReplyFinished);

    // Qt5 兼容: 使用 error 信号
    connect(m_currentReply,
            static_cast<void(QNetworkReply::*)(QNetworkReply::NetworkError)>(&QNetworkReply::error),
            this, &LLMClient::onReplyError);
}

void LLMClient::sendSimpleChat(const QString &systemPrompt, const QString &userMessage, bool stream)
{
    QJsonArray messages;

    if (!systemPrompt.isEmpty()) {
        QJsonObject sysMsg;
        sysMsg["role"] = "system";
        sysMsg["content"] = systemPrompt;
        messages.append(sysMsg);
    }

    QJsonObject userMsg;
    userMsg["role"] = "user";
    userMsg["content"] = userMessage;
    messages.append(userMsg);

    sendChat(messages, stream);
}

void LLMClient::cancel()
{
    if (m_currentReply) {
        m_currentReply->abort();
        m_currentReply->deleteLater();
        m_currentReply = nullptr;
    }
    m_streamBuffer.clear();
}

void LLMClient::healthCheck()
{
    QUrl url;
    url.setScheme("http");
    url.setHost(m_host);
    url.setPort(m_port);
    url.setPath("/health");

    QNetworkRequest request(url);
    QNetworkReply *reply = m_manager->get(request);

    connect(reply, &QNetworkReply::finished, this, [this, reply]() {
        bool ok = (reply->error() == QNetworkReply::NoError);
        reply->deleteLater();
        emit healthResult(ok);
    });
}

void LLMClient::onReplyReadyRead()
{
    if (!m_currentReply)
        return;

    // 读取新数据追加到缓冲区
    QByteArray newData = m_currentReply->readAll();
    m_streamBuffer.append(newData);

    // SSE 格式: 每条消息以 "data: " 开头，以 "\n\n" 分隔
    while (true) {
        int idx = m_streamBuffer.indexOf("\n\n");
        if (idx < 0)
            break;

        QByteArray lineData = m_streamBuffer.left(idx);
        m_streamBuffer = m_streamBuffer.mid(idx + 2);

        QString chunk = parseSSEChunk(lineData);
        if (!chunk.isEmpty()) {
            emit streamChunk(chunk);
        }
    }
}

QString LLMClient::parseSSEChunk(const QByteArray &data)
{
    // SSE 行格式: "data: {json}" 或 "data: [DONE]"
    QString text = QString::fromUtf8(data).trimmed();

    if (!text.startsWith("data:"))
        return QString();

    text = text.mid(5).trimmed();  // 去掉 "data: " 前缀

    if (text == "[DONE]")
        return QString();

    // 解析 JSON: {"choices":[{"delta":{"content":"text"}}]}
    QJsonDocument doc = QJsonDocument::fromJson(text.toUtf8());
    if (doc.isNull())
        return QString();

    QJsonObject root = doc.object();
    QJsonArray choices = root["choices"].toArray();
    if (choices.isEmpty())
        return QString();

    QJsonObject choice = choices[0].toObject();
    QJsonObject delta = choice["delta"].toObject();

    // 流式模式用 delta.content
    if (delta.contains("content")) {
        return delta["content"].toString();
    }

    // 非流式模式用 message.content
    QJsonObject message = choice["message"].toObject();
    if (message.contains("content")) {
        return message["content"].toString();
    }

    return QString();
}

void LLMClient::onReplyFinished()
{
    if (!m_currentReply)
        return;

    // 处理缓冲区中剩余的数据
    if (!m_streamBuffer.isEmpty()) {
        QString chunk = parseSSEChunk(m_streamBuffer);
        if (!chunk.isEmpty()) {
            emit streamChunk(chunk);
        }
        m_streamBuffer.clear();
    }

    // 检查是否有错误
    if (m_currentReply->error() != QNetworkReply::NoError &&
        m_currentReply->error() != QNetworkReply::OperationCanceledError) {
        emit errorOccurred(m_currentReply->errorString());
    }

    // 非流式模式: 提取完整响应
    // (流式模式已通过 streamChunk 逐步发送)
    QByteArray fullData = m_currentReply->readAll();
    if (!fullData.isEmpty()) {
        // 可能是非流式响应
        QJsonDocument doc = QJsonDocument::fromJson(fullData);
        if (!doc.isNull()) {
            QJsonObject root = doc.object();
            QJsonArray choices = root["choices"].toArray();
            if (!choices.isEmpty()) {
                QJsonObject choice = choices[0].toObject();
                QJsonObject message = choice["message"].toObject();
                if (message.contains("content")) {
                    emit responseReceived(message["content"].toString());
                }
            }
        }
    }

    emit streamFinished();

    m_currentReply->deleteLater();
    m_currentReply = nullptr;
}

void LLMClient::onReplyError(QNetworkReply::NetworkError code)
{
    if (code != QNetworkReply::OperationCanceledError) {
        QString errorMsg = QString("网络错误(%1): %2")
            .arg(code)
            .arg(m_currentReply ? m_currentReply->errorString() : "未知错误");
        emit errorOccurred(errorMsg);
    }
}
