/**
 * chatwindow.h - 对话窗口
 *
 * 主界面: 聊天显示区 + 输入框 + 快捷操作
 * 集成 DataAnalyzer，展示流式LLM响应和数据库上下文
 */

#ifndef CHATWINDOW_H
#define CHATWINDOW_H

#include <QMainWindow>
#include <QTextEdit>
#include <QLineEdit>
#include <QPushButton>
#include <QLabel>
#include <QStatusBar>
#include "dataanalyzer.h"

class ChatWindow : public QMainWindow
{
    Q_OBJECT

public:
    explicit ChatWindow(const QString &configPath, QWidget *parent = nullptr);
    ~ChatWindow();

private slots:
    void onSendClicked();
    void onInputReturnPressed();
    void onLoadDataClicked();
    void onClearChatClicked();
    void onCheckHealthClicked();

    // DataAnalyzer 信号处理
    void onAnalysisStarted(const QString &dataContext);
    void onAnalysisChunk(const QString &chunk);
    void onAnalysisFinished();
    void onErrorOccurred(const QString &errorMsg);
    void onHealthResult(bool dbOk, bool llmOk);

private:
    // UI 组件
    QTextEdit *m_chatDisplay;
    QLineEdit *m_inputField;
    QPushButton *m_sendBtn;
    QPushButton *m_loadDataBtn;
    QPushButton *m_clearBtn;
    QPushButton *m_healthBtn;
    QLabel *m_statusLabel;

    // 核心逻辑
    DataAnalyzer *m_analyzer;

    // 状态
    QString m_currentResponse;  // 当前流式响应累积

    // 初始化
    void setupUI();
    void loadConfig(const QString &configPath);
    void appendMessage(const QString &role, const QString &content);
    void appendSystemMessage(const QString &msg);
    void appendDataContext(const QString &context);
    void setControlsEnabled(bool enabled);
};

#endif // CHATWINDOW_H
