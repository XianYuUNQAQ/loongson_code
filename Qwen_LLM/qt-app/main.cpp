/**
 * main.cpp - 应用入口
 *
 * Qwen 数据分析助手 - 龙芯2K3000本地部署
 * 基于 Qt5 + llama-server + MySQL 的端侧AI数据分析应用
 */

#include <QApplication>
#include <QFile>
#include "chatwindow.h"

int main(int argc, char *argv[])
{
    QApplication app(argc, argv);
    app.setApplicationName("Qwen 数据分析助手");
    app.setApplicationVersion("1.0.0");

    // 加载配置文件
    QString configPath = "app_config.json";
    if (argc > 1) {
        configPath = argv[1];
    }

    ChatWindow window(configPath);
    window.setWindowTitle("Qwen 数据分析助手 - 龙芯2K3000");
    window.resize(800, 600);
    window.show();

    return app.exec();
}
