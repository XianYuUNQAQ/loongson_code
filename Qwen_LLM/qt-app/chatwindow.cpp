/**
 * chatwindow.cpp - 对话窗口实现
 *
 * 提供完整的聊天界面，集成数据库查询和LLM流式响应。
 */

#include "chatwindow.h"
#include <QVBoxLayout>
#include <QHBoxLayout>
#include <QFile>
#include <QJsonDocument>
#include <QJsonObject>
#include <QDateTime>
#include <QScrollBar>
#include <QFont>
#include <QIcon>

ChatWindow::ChatWindow(const QString &configPath, QWidget *parent)
    : QMainWindow(parent)
    , m_analyzer(new DataAnalyzer(this))
    , m_currentResponse()
{
    setupUI();
    loadConfig(configPath);
}

ChatWindow::~ChatWindow()
{
}

void ChatWindow::setupUI()
{
    // 中央部件
    QWidget *centralWidget = new QWidget(this);
    setCentralWidget(centralWidget);

    QVBoxLayout *mainLayout = new QVBoxLayout(centralWidget);
    mainLayout->setSpacing(8);
    mainLayout->setContentsMargins(12, 12, 12, 12);

    // --- 顶部操作栏 ---
    QHBoxLayout *topBar = new QHBoxLayout();

    m_loadDataBtn = new QPushButton("加载业务数据", this);
    m_clearBtn = new QPushButton("清空对话", this);
    m_healthBtn = new QPushButton("检查连接", this);
    m_statusLabel = new QLabel("状态: 未连接", this);

    topBar->addWidget(m_loadDataBtn);
    topBar->addWidget(m_clearBtn);
    topBar->addWidget(m_healthBtn);
    topBar->addStretch();
    topBar->addWidget(m_statusLabel);

    mainLayout->addLayout(topBar);

    // --- 聊天显示区 ---
    m_chatDisplay = new QTextEdit(this);
    m_chatDisplay->setReadOnly(true);
    m_chatDisplay->setFont(QFont("Monospace", 10));

    // 样式
    m_chatDisplay->setStyleSheet(
        "QTextEdit {"
        "  background-color: #fafafa;"
        "  border: 1px solid #ddd;"
        "  border-radius: 6px;"
        "  padding: 8px;"
        "}"
    );

    mainLayout->addWidget(m_chatDisplay, 1);

    // --- 输入区 ---
    QHBoxLayout *inputLayout = new QHBoxLayout();

    m_inputField = new QLineEdit(this);
    m_inputField->setPlaceholderText("输入问题，如：本月销售额最高的产品是什么？");
    m_inputField->setMinimumHeight(36);

    m_sendBtn = new QPushButton("发送", this);
    m_sendBtn->setMinimumHeight(36);
    m_sendBtn->setMinimumWidth(80);

    inputLayout->addWidget(m_inputField);
    inputLayout->addWidget(m_sendBtn);

    mainLayout->addLayout(inputLayout);

    // --- 信号连接 ---
    connect(m_sendBtn, &QPushButton::clicked, this, &ChatWindow::onSendClicked);
    connect(m_inputField, &QLineEdit::returnPressed, this, &ChatWindow::onInputReturnPressed);
    connect(m_loadDataBtn, &QPushButton::clicked, this, &ChatWindow::onLoadDataClicked);
    connect(m_clearBtn, &QPushButton::clicked, this, &ChatWindow::onClearChatClicked);
    connect(m_healthBtn, &QPushButton::clicked, this, &ChatWindow::onCheckHealthClicked);

    // DataAnalyzer 信号
    connect(m_analyzer, &DataAnalyzer::analysisStarted, this, &ChatWindow::onAnalysisStarted);
    connect(m_analyzer, &DataAnalyzer::analysisChunk, this, &ChatWindow::onAnalysisChunk);
    connect(m_analyzer, &DataAnalyzer::analysisFinished, this, &ChatWindow::onAnalysisFinished);
    connect(m_analyzer, &DataAnalyzer::errorOccurred, this, &ChatWindow::onErrorOccurred);
    connect(m_analyzer, &DataAnalyzer::healthResult, this, &ChatWindow::onHealthResult);

    // 欢迎消息
    appendSystemMessage("Qwen 数据分析助手已启动 (龙芯2K3000)");
    appendSystemMessage("请先点击「检查连接」确认数据库和LLM服务状态");
    appendSystemMessage("然后输入问题，助手将自动查询数据库并用AI分析");
}

void ChatWindow::loadConfig(const QString &configPath)
{
    QFile file(configPath);
    if (!file.open(QIODevice::ReadOnly)) {
        appendSystemMessage(QString("配置文件加载失败: %1 (使用默认配置)").arg(configPath));

        // 默认配置
        m_analyzer->initialize(
            "127.0.0.1", 3306, "business_db", "qt_app", "QtApp@2025",
            "127.0.0.1", 8080, "Qwen2.5-0.5B-Instruct",
            "你是一个数据分析助手。请基于提供的数据库数据给出准确、简洁的分析。",
            0.7, 0.8, 1024
        );
        return;
    }

    QByteArray data = file.readAll();
    file.close();

    QJsonDocument doc = QJsonDocument::fromJson(data);
    QJsonObject config = doc.object();

    QJsonObject llmConfig = config["llm_server"].toObject();
    QJsonObject dbConfig = config["mysql"].toObject();
    QString systemPrompt = config["system_prompt"].toString(
        "你是一个数据分析助手。请基于数据给出准确、简洁的分析。");

    bool ok = m_analyzer->initialize(
        dbConfig["host"].toString("127.0.0.1"),
        dbConfig["port"].toInt(3306),
        dbConfig["database"].toString("business_db"),
        dbConfig["username"].toString("qt_app"),
        dbConfig["password"].toString("QtApp@2025"),
        llmConfig["host"].toString("127.0.0.1"),
        llmConfig["port"].toInt(8080),
        llmConfig["model"].toString("Qwen2.5-0.5B-Instruct"),
        systemPrompt,
        (float)llmConfig["temperature"].toDouble(0.7),
        (float)llmConfig["top_p"].toDouble(0.8),
        llmConfig["max_tokens"].toInt(1024)
    );

    if (ok) {
        m_statusLabel->setText("状态: 数据库已连接");
        m_statusLabel->setStyleSheet("color: green; font-weight: bold;");
    } else {
        m_statusLabel->setText("状态: 数据库连接失败");
        m_statusLabel->setStyleSheet("color: red; font-weight: bold;");
    }
}

void ChatWindow::appendMessage(const QString &role, const QString &content)
{
    QString color;
    QString prefix;

    if (role == "user") {
        color = "#185FA5";
        prefix = "你";
    } else if (role == "assistant") {
        color = "#0F6E56";
        prefix = "AI";
    } else {
        color = "#888";
        prefix = role;
    }

    QString timestamp = QDateTime::currentDateTime().toString("HH:mm:ss");
    QString html = QString("<p style='margin:4px 0;'>"
                           "<span style='color:%1; font-weight:bold;'>[%1] %2:</span> "
                           "<span style='color:#333;'>%3</span>"
                           "</p>")
                       .arg(color)
                       .arg(prefix)
                       .arg(timestamp)
                       .arg(content.toHtmlEscaped().replace("\n", "<br>"));

    m_chatDisplay->append(html);

    // 自动滚动到底部
    QScrollBar *bar = m_chatDisplay->verticalScrollBar();
    bar->setValue(bar->maximum());
}

void ChatWindow::appendSystemMessage(const QString &msg)
{
    QString timestamp = QDateTime::currentDateTime().toString("HH:mm:ss");
    QString html = QString("<p style='margin:4px 0; color:#999; font-size:11px;'>"
                           "[%1] %2</p>")
                       .arg(timestamp)
                       .arg(msg.toHtmlEscaped());
    m_chatDisplay->append(html);
}

void ChatWindow::appendDataContext(const QString &context)
{
    QString html = QString("<div style='background:#f0f7ff; border:1px solid #cce; "
                           "border-radius:4px; padding:8px; margin:4px 0;'>"
                           "<span style='color:#185FA5; font-weight:bold; font-size:11px;'>"
                           "数据库查询结果:</span>"
                           "<pre style='margin:4px 0; font-size:11px; color:#333;'>%1</pre>"
                           "</div>")
                       .arg(context.toHtmlEscaped());

    m_chatDisplay->append(html);

    QScrollBar *bar = m_chatDisplay->verticalScrollBar();
    bar->setValue(bar->maximum());
}

void ChatWindow::setControlsEnabled(bool enabled)
{
    m_sendBtn->setEnabled(enabled);
    m_inputField->setEnabled(enabled);
    m_loadDataBtn->setEnabled(enabled);
}

void ChatWindow::onSendClicked()
{
    QString text = m_inputField->text().trimmed();
    if (text.isEmpty())
        return;

    m_inputField->clear();
    appendMessage("user", text);

    // 判断是否需要查询数据库
    // 包含数据相关关键词时走 analyze，否则走 chat
    bool needData = text.contains("销售") || text.contains("订单") ||
                    text.contains("产品") || text.contains("库存") ||
                    text.contains("用户") || text.contains("客户") ||
                    text.contains("统计") || text.contains("分析") ||
                    text.contains("排行") || text.contains("排名") ||
                    text.contains("金额") || text.contains("营收");

    if (needData) {
        m_analyzer->analyze(text);
    } else {
        m_analyzer->chat(text);
    }

    setControlsEnabled(false);
    m_currentResponse.clear();

    // 占位: AI 响应开始
    appendMessage("assistant", "");
}

void ChatWindow::onInputReturnPressed()
{
    onSendClicked();
}

void ChatWindow::onLoadDataClicked()
{
    if (!m_analyzer->isDbConnected()) {
        appendSystemMessage("数据库未连接，无法加载数据");
        return;
    }

    appendSystemMessage("正在加载业务数据...");
    QString summary = m_analyzer->loadSummary();
    appendDataContext(summary);
}

void ChatWindow::onClearChatClicked()
{
    m_chatDisplay->clear();
    appendSystemMessage("对话已清空");
}

void ChatWindow::onCheckHealthClicked()
{
    appendSystemMessage("正在检查连接状态...");
    m_analyzer->checkHealth();
}

void ChatWindow::onAnalysisStarted(const QString &dataContext)
{
    appendDataContext(dataContext);
}

void ChatWindow::onAnalysisChunk(const QString &chunk)
{
    m_currentResponse += chunk;

    // 更新最后一条 AI 消息
    // 简单实现: 移除最后一段，重新添加
    QTextCursor cursor = m_chatDisplay->textCursor();
    cursor.movePosition(QTextCursor::End);

    // 找到最后一个 "AI:" 的位置
    QString fullText = m_chatDisplay->toPlainText();
    int lastAiPos = fullText.lastIndexOf("[AI]");
    if (lastAiPos >= 0) {
        // 移除从 [AI] 开始的所有内容
        cursor.setPosition(lastAiPos, QTextCursor::MoveMode::KeepAnchor);
        cursor.removeSelectedText();

        // 重新添加
        QString timestamp = QDateTime::currentDateTime().toString("HH:mm:ss");
        QString html = QString("<p style='margin:4px 0;'>"
                               "<span style='color:#0F6E56; font-weight:bold;'>[AI] %1:</span> "
                               "<span style='color:#333;'>%2</span>"
                               "</p>")
                           .arg(timestamp)
                           .arg(m_currentResponse.toHtmlEscaped().replace("\n", "<br>"));
        m_chatDisplay->append(html);
    }

    QScrollBar *bar = m_chatDisplay->verticalScrollBar();
    bar->setValue(bar->maximum());
}

void ChatWindow::onAnalysisFinished()
{
    setControlsEnabled(true);
    m_inputField->setFocus();

    if (m_currentResponse.isEmpty()) {
        appendSystemMessage("(AI 无响应)");
    } else {
        appendSystemMessage("(响应完成)");
    }
}

void ChatWindow::onErrorOccurred(const QString &errorMsg)
{
    setControlsEnabled(true);
    appendSystemMessage(QString("错误: %1").arg(errorMsg));
}

void ChatWindow::onHealthResult(bool dbOk, bool llmOk)
{
    QString status;
    QString color;

    if (dbOk && llmOk) {
        status = "状态: 数据库已连接 | LLM服务在线";
        color = "green";
    } else if (dbOk && !llmOk) {
        status = "状态: 数据库已连接 | LLM服务离线";
        color = "#e67e00";
    } else if (!dbOk && llmOk) {
        status = "状态: 数据库离线 | LLM服务在线";
        color = "#e67e00";
    } else {
        status = "状态: 数据库离线 | LLM服务离线";
        color = "red";
    }

    m_statusLabel->setText(status);
    m_statusLabel->setStyleSheet(QString("color:%1; font-weight:bold;").arg(color));

    appendSystemMessage(QString("连接检查完成: %1").arg(status));
}
