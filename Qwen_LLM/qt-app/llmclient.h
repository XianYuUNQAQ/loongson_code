/**
 * llmclient.h - LLM HTTP 客户端
 *
 * 封装与 llama-server 的 HTTP 通信，使用 OpenAI 兼容 API。
 * 支持流式(SSE)和非流式两种模式。
 *
 * llama-server 端点:
 *   POST http://host:port/v1/chat/completions
 *   Body: {"messages": [...], "stream": true/false, "temperature": 0.7}
 */

#ifndef LLMCLIENT_H
#define LLMCLIENT_H

#include <QObject>
#include <QString>
#include <QNetworkAccessManager>
#include <QNetworkReply>
#include <QJsonArray>
#include <QJsonObject>

class LLMClient : public QObject
{
    Q_OBJECT

public:
    explicit LLMClient(QObject *parent = nullptr);
    ~LLMClient();

    // 配置服务器连接
    void setServer(const QString &host, int port);
    void setModel(const QString &model);
    void setParams(float temperature, float topP, int maxTokens);

    // 发送对话请求
    // messages: [{"role":"system","content":"..."},{"role":"user","content":"..."}]
    // stream: true=流式输出(SSE), false=等待完整响应
    void sendChat(const QJsonArray &messages, bool stream = true);

    // 发送简单对话 (便捷方法)
    void sendSimpleChat(const QString &systemPrompt, const QString &userMessage, bool stream = true);

    // 取消当前请求
    void cancel();

    // 健康检查
    void healthCheck();

signals:
    // 流式模式: 每收到一个文本片段触发
    void streamChunk(const QString &chunk);

    // 流式模式: 流结束
    void streamFinished();

    // 非流式模式: 完整响应
    void responseReceived(const QString &response);

    // 错误
    void errorOccurred(const QString &errorMsg);

    // 健康检查结果
    void healthResult(bool ok);

private slots:
    void onReplyReadyRead();
    void onReplyFinished();
    void onReplyError(QNetworkReply::NetworkError code);

private:
    QNetworkAccessManager *m_manager;
    QNetworkReply *m_currentReply;

    QString m_host;
    int m_port;
    QString m_model;
    float m_temperature;
    float m_topP;
    int m_maxTokens;

    QByteArray m_streamBuffer;  // SSE 流缓冲区

    // 解析 SSE 数据行
    QString parseSSEChunk(const QByteArray &data);

    // 构建 OpenAI 兼容请求体
    QJsonObject buildRequestBody(const QJsonArray &messages, bool stream);
};

#endif // LLMCLIENT_H
