/*
 * ================================================================
 *  ESP32-WROOM 多传感器采集 (Arduino IDE / C 风格)
 * ================================================================
 *  特点:
 *    - 纯 C 过程式编程，不使用任何 class
 *    - 不依赖任何第三方库（仅用 Arduino 内置 Wire）
 *    - DHT11/DHT22 单总线时序手写实现，自动区分两种格式
 *    - MAX30102 I2C 寄存器直接操作
 *    - SpO2 / 心率算法自包含
 *    - WiFi + MQTT 联网上传（JSON 格式）
 *
 *  硬件连接（ESP32 GPIO）:
 *    MQ2        AO -> 34         3.3V
 *               DO -> 14         可选（未接请改为 -1）
 *    SW-420     DO -> 12         3.3V
 *    DHT11/22   DATA -> 4         3.3V  （建议 DATA 与 3V3 间加 4.7k~10k 上拉电阻）
 *    MAX30102   SDA -> 21        3.3V
 *               SCL -> 22
 *               INT -> 23         可选
 *    按钮 S1    GPIO16（内部上拉，另一端接地）
 *
 *  使用方法:
 *    1. Arduino IDE -> 工具 -> 开发板 -> ESP32 Dev Module
 *    2. 打开本文件，点击上传
 *    3. 串口监视器设为 115200 波特率
 * ================================================================
 */

#include <Wire.h>
#include <WiFi.h>
#include <PubSubClient.h>

/* ======================== 引脚定义 ======================== */
#define PIN_MQ2_AO          34
#define PIN_MQ2_DO          14      // 未接 DO 时请改为 -1
#define PIN_SW420_DO        12
#define PIN_DHT11           4
#define PIN_BUTTON          16
#define PIN_MAX30102_INT    23

/* ======================== MQ2 软件阈值 ======================== */
#define MQ2_ALARM_RAW       3500    // 原始 ADC 超过此值视为报警

/* ======================== WiFi 配置 ======================== */
#define WIFI_SSID           "MERCURY_60A7"
#define WIFI_PASS           "verygood404"

/* ======================== MQTT 配置 ======================== */
#define MQTT_BROKER         "192.168.1.103"
#define MQTT_PORT           1883
#define MQTT_TOPIC          "esp32/sensors"
#define MQTT_ALARM_TOPIC    "esp32/alarm"
#define MQTT_SW420_TOPIC    "esp32/sw420"
#define MQTT_CLIENT_ID      "ESP32_SensorHub"

/* ======================== MAX30102 寄存器 ======================== */
#define MAX30102_ADDR       0x57
#define SAMPLE_COUNT        100

#define REG_INTR_STATUS_1   0x00
#define REG_INTR_STATUS_2   0x01
#define REG_INTR_ENABLE_1   0x02
#define REG_INTR_ENABLE_2   0x03
#define REG_FIFO_WR_PTR     0x04
#define REG_OVF_COUNTER     0x05
#define REG_FIFO_RD_PTR     0x06
#define REG_FIFO_DATA       0x07
#define REG_FIFO_CONFIG     0x08
#define REG_MODE_CONFIG     0x09
#define REG_SPO2_CONFIG     0x0A
#define REG_LED1_PA         0x0B
#define REG_LED2_PA         0x0C
#define REG_PART_ID         0xFF

/* ======================== 全局状态 ======================== */
static bool max_available = false;
static WiFiClient    wifi_client;
static PubSubClient  mqtt_client(wifi_client);

/* 按钮去抖状态 */
static int  btn_last_stable = HIGH;      /* 上次稳定状态 (HIGH=松开, LOW=按下) */
static int  btn_last_read   = HIGH;      /* 上次读取值 */
static unsigned long btn_debounce_time = 0;
#define BTN_DEBOUNCE_MS    50            /* 去抖时间 50ms */

/* 报警冷却：避免按钮长按重复触发 */
static unsigned long last_alarm_time = 0;
#define ALARM_COOLDOWN_MS   3000          /* 冷却时间 3秒 */

/* SW420 占空比采样 */
#define SW420_SAMPLE_WINDOW_MS  100      /* 采样窗口 100ms */
#define SW420_SAMPLE_INTERVAL_US 800     /* 采样间隔 800us (约1250Hz) */
#define SW420_INTENSITY_THRESH   15      /* 震动强度阈值 % */

/* ======================== 函数声明 ======================== */
/* WiFi / MQTT */
static void  wifi_connect(void);
static void  mqtt_reconnect(void);
static void  mqtt_publish(int mq2_raw, float mq2_v, int mq2_do, int mq2_alarm,
                          int sw, float temp, float hum, int dht_ok,
                          int btn, int32_t hr, int8_t hr_v,
                          int32_t spo2, int8_t spo2_v);
static void  mqtt_publish_alarm(int btn_state);
static void  mqtt_publish_sw420(int intensity);
static int   calc_sw420_intensity(void);
/* I2C */
static void  i2c_scan(void);
/* DHT11/22 */
static int   dht_read_raw(uint8_t data[5]);
static int   dht_read(float *temp, float *hum);
/* MAX30102 */
static void  max_write_reg(uint8_t reg, uint8_t val);
static uint8_t max_read_reg(uint8_t reg);
static void  max_read_burst(uint8_t reg, uint8_t *buf, int len);
static int   max_configure(void);
static int   max_read_hr_spo2(int32_t *hr, int8_t *hr_v,
                              int32_t *spo2, int8_t *spo2_v);
/* SpO2 算法 */
static void  calc_hr_spo2(uint32_t *ir_buf, int32_t n, uint32_t *red_buf,
                          int32_t *spo2, int8_t *spo2_v,
                          int32_t *hr, int8_t *hr_v);

/* ================================================================
 *  Arduino 入口
 * ================================================================ */
void setup(void)
{
    Serial.begin(115200);
    delay(1000);

    Serial.println("\n--------------------------------------");
    Serial.println("  ESP32 多传感器采集 (Arduino / C)");
    Serial.println("--------------------------------------");

    /* WiFi 连接 */
    Serial.printf("\n[WiFi]  连接 %s ...\n", WIFI_SSID);
    wifi_connect();

    /* MQTT 连接 */
    mqtt_client.setServer(MQTT_BROKER, MQTT_PORT);
    mqtt_reconnect();

    /* GPIO */
    if (PIN_MQ2_DO >= 0) pinMode(PIN_MQ2_DO, INPUT_PULLUP);
    pinMode(PIN_SW420_DO, INPUT);
    pinMode(PIN_BUTTON, INPUT_PULLUP);

    /* ADC: 12 位分辨率, 0~3.3V 量程 */
    analogReadResolution(12);
    analogSetAttenuation(ADC_11db);

    /* I2C: SDA=21, SCL=22, 100kHz（面包板建议用 100kHz，更稳定） */
    Wire.begin(21, 22);
    Wire.setClock(100000);
    i2c_scan();

    /* MAX30102 配置 */
    max_available = max_configure();

    Serial.println("\n开始循环采集...\n");
}

void loop(void)
{
    /* 维持 WiFi 连接 */
    if (WiFi.status() != WL_CONNECTED) {
        Serial.println("[WiFi]  连接断开，尝试重连...");
        WiFi.reconnect();
        int wifi_retry = 0;
        while (WiFi.status() != WL_CONNECTED && wifi_retry < 30) {
            delay(500);
            Serial.print(".");
            wifi_retry++;
        }
        if (WiFi.status() == WL_CONNECTED) {
            Serial.printf("\n[WiFi]  已重连! IP: %s\n",
                          WiFi.localIP().toString().c_str());
        } else {
            Serial.println("\n[WiFi]  重连失败，跳过本次上传");
            delay(5000);
            return;
        }
    }

    /* 维持 MQTT 连接 */
    if (!mqtt_client.connected()) {
        mqtt_reconnect();
    }
    mqtt_client.loop();

    /* MAX30102 变量（提前声明，供 MQTT 发布使用） */
    int32_t hr = -999, spo2 = -999;
    int8_t  hr_v = 0, spo2_v = 0;
    int dht_ok = 0;

    /* ---- MQ2 ---- */
    int mq2_raw = analogRead(PIN_MQ2_AO);
    float mq2_v = (float)mq2_raw * 3.3f / 4095.0f;
    int mq2_do = 1;  // 默认正常
    if (PIN_MQ2_DO >= 0) mq2_do = digitalRead(PIN_MQ2_DO);
    int mq2_alarm = (mq2_do == 0 || mq2_raw > MQ2_ALARM_RAW);
    Serial.printf("[MQ2]   ADC=%d  V=%.3f  DO=%d  %s\n",
                  mq2_raw, mq2_v, mq2_do,
                  mq2_alarm ? "!!报警!!" : "正常");

    /* ---- SW420（占空比法计算震动强度）---- */
    int sw_intensity = calc_sw420_intensity();
    int sw = (sw_intensity >= SW420_INTENSITY_THRESH) ? 1 : 0;
    Serial.printf("[SW420] intensity=%d%%  %s\n", sw_intensity,
                  sw ? "检测到震动!" : "无震动");

    /* ---- DHT11/22 ---- */
    float temp = -999.0f, hum = -999.0f;
    if (dht_read(&temp, &hum) == 0) {
        dht_ok = 1;
        Serial.printf("[DHT]   T=%.1fC  H=%.1f%%\n", temp, hum);
    } else {
        Serial.println("[DHT]   读取失败");
    }

    /* ---- 按钮（去抖 + 边沿检测）---- */
    int btn_raw = digitalRead(PIN_BUTTON);
    int btn = btn_last_stable;  /* 默认使用上次稳定值 */

    /* 去抖逻辑 */
    if (btn_raw != btn_last_read) {
        btn_debounce_time = millis();  /* 复位去抖计时器 */
    }
    btn_last_read = btn_raw;

    if ((millis() - btn_debounce_time) > BTN_DEBOUNCE_MS) {
        /* 状态稳定 */
        if (btn_raw != btn_last_stable) {
            /* 边沿检测：状态变化 */
            btn_last_stable = btn_raw;
            btn = btn_raw;
            /* 立即发送报警消息（仅按钮按下且冷却期外） */
            if (btn_raw == LOW && (millis() - last_alarm_time) > ALARM_COOLDOWN_MS) {
                mqtt_publish_alarm(btn_raw);
                last_alarm_time = millis();
            }
            /* 松开也通知（取消报警） */
            if (btn_raw == HIGH) {
                mqtt_publish_alarm(btn_raw);
            }
        }
    }
    Serial.printf("[BTN]   %s %s\n",
                  btn_last_stable ? "松开" : "按下",
                  (btn_last_stable == LOW) ? "!! 已发送报警 !!" : "");

    /* ---- MAX30102 ---- */
    if (max_available) {
        Serial.print("[MAX]   采集中(约4秒)...");
        if (max_read_hr_spo2(&hr, &hr_v, &spo2, &spo2_v) == 0) {
            Serial.println();
            if (hr_v)
                Serial.printf("        心率 = %ld bpm\n", (long)hr);
            else
                Serial.println("        心率 = 无效");
            if (spo2_v)
                Serial.printf("        血氧 = %ld%%\n", (long)spo2);
            else
                Serial.println("        血氧 = 无效");
        } else {
            Serial.println(" 读取失败");
        }
    } else {
        Serial.println("[MAX]   设备未连接");
    }

    /* ---- MQTT 发布 ---- */
    mqtt_publish(mq2_raw, mq2_v, mq2_do, mq2_alarm,
                 sw, sw_intensity, temp, hum, dht_ok,
                 btn, hr, hr_v, spo2, spo2_v);

    /* SW420 独立主题（供融合检测使用） */
    mqtt_publish_sw420(sw_intensity);

    Serial.println("--------------------------------------\n");
    delay(2000);
}

/* ======================== DHT 类型选择 ======================== */
#define DHT_TYPE            11      // 11=DHT11, 22=DHT22

/* ================================================================
 *  WiFi 连接
 * ================================================================ */
static void wifi_connect(void)
{
    WiFi.mode(WIFI_STA);
    WiFi.begin(WIFI_SSID, WIFI_PASS);

    int retry = 0;
    while (WiFi.status() != WL_CONNECTED && retry < 30) {
        delay(500);
        Serial.print(".");
        retry++;
    }

    if (WiFi.status() == WL_CONNECTED) {
        Serial.printf("\n[WiFi]  已连接! IP: %s\n",
                      WiFi.localIP().toString().c_str());
    } else {
        Serial.println("\n[WiFi]  连接失败，将继续尝试...");
    }
}

/* ================================================================
 *  MQTT 重连
 * ================================================================ */
static void mqtt_reconnect(void)
{
    int retry = 0;
    while (!mqtt_client.connected() && retry < 10) {
        Serial.printf("[MQTT]  连接 %s:%d (重试 %d/10)...\n", MQTT_BROKER, MQTT_PORT, retry + 1);
        if (mqtt_client.connect(MQTT_CLIENT_ID)) {
            Serial.println("[MQTT]  已连接!");
            return;
        }
        Serial.printf("[MQTT]  失败 rc=%d, 2秒后重试\n",
                      mqtt_client.state());
        delay(2000);
        retry++;
    }
    if (!mqtt_client.connected()) {
        Serial.println("[MQTT]  重连用尽，下次 loop 再试");
    }
}

/* ================================================================
 *  MQTT 发布传感器数据（JSON 格式）
 * ================================================================ */
static void mqtt_publish(int mq2_raw, float mq2_v, int mq2_do, int mq2_alarm,
                          int sw, int sw_intensity, float temp, float hum, int dht_ok,
                          int btn, int32_t hr, int8_t hr_v,
                          int32_t spo2, int8_t spo2_v)
{
    if (!mqtt_client.connected()) {
        Serial.println("[MQTT]  未连接，跳过发布");
        return;
    }

    char json[512];
    int n = snprintf(json, sizeof(json),
        "{"
        "\"mq2\":{\"adc\":%d,\"v\":%.3f,\"do\":%d,\"alarm\":%d},"
        "\"sw420\":%d,"
        "\"sw_intensity\":%d,"
        "\"dht\":{\"ok\":%d,\"temp\":%.1f,\"hum\":%.1f},"
        "\"btn\":%d,"
        "\"max\":{\"hr\":%ld,\"hr_v\":%d,\"spo2\":%ld,\"spo2_v\":%d}"
        "}",
        mq2_raw, mq2_v, mq2_do, mq2_alarm,
        sw, sw_intensity,
        dht_ok, temp, hum,
        btn,
        (long)hr, hr_v, (long)spo2, spo2_v);

    if (n <= 0 || n >= sizeof(json)) {
        Serial.printf("[MQTT]  JSON 缓冲区溢出 (n=%d)\n", n);
        return;
    }

    Serial.printf("[MQTT]  发布 (%d bytes): %s\n", n, json);

    if (mqtt_client.publish(MQTT_TOPIC, json)) {
        Serial.println("[MQTT]  数据已发布");
    } else {
        Serial.println("[MQTT]  发布失败");
    }
}

/* ================================================================
 *  MQTT 发布按钮报警（独立主题，立即发送）
 * ================================================================ */
static void mqtt_publish_alarm(int btn_state)
{
    if (!mqtt_client.connected()) {
        Serial.println("[ALARM] MQTT未连接，尝试重连...");
        mqtt_reconnect();
        if (!mqtt_client.connected()) {
            Serial.println("[ALARM] 重连失败，报警未发送!");
            return;
        }
    }

    unsigned long now = millis();
    char json[128];
    int n = snprintf(json, sizeof(json),
        "{\"type\":\"btn_press\",\"status\":%d,\"ts\":%lu}",
        btn_state, now);

    if (n <= 0 || n >= (int)sizeof(json)) {
        Serial.println("[ALARM] JSON缓冲区溢出");
        return;
    }

    Serial.printf("[ALARM] 发布报警: %s\n", json);
    if (mqtt_client.publish(MQTT_ALARM_TOPIC, json)) {
        Serial.println("[ALARM] ✅ 报警已发送!");
    } else {
        Serial.println("[ALARM] ❌ 报警发送失败");
    }
}

/* ================================================================
 *  SW420 震动强度计算（占空比法）
 *
 *  原理: 在 100ms 采样窗口内，以约 1250Hz 频率读取 SW420 数字输出，
 *        统计高电平占比作为震动强度百分比。
 *
 *        高电平占比越高 = 震动越剧烈
 *
 *  返回值: 0~100（震动强度百分比）
 * ================================================================ */
static int calc_sw420_intensity(void)
{
    unsigned long start_us = micros();
    unsigned long end_us = start_us + (unsigned long)SW420_SAMPLE_WINDOW_MS * 1000UL;
    unsigned long high_count = 0;
    unsigned long sample_count = 0;

    while (micros() < end_us) {
        if (digitalRead(PIN_SW420_DO) == HIGH) {
            high_count++;
        }
        sample_count++;
        delayMicroseconds(SW420_SAMPLE_INTERVAL_US);
    }

    if (sample_count == 0) return 0;
    return (int)(high_count * 100 / sample_count);
}

/* ================================================================
 *  MQTT 发布 SW420 独立主题（供融合检测引擎使用）
 *  主题: esp32/sw420
 * ================================================================ */
static void mqtt_publish_sw420(int intensity)
{
    if (!mqtt_client.connected()) return;

    char json[80];
    int n = snprintf(json, sizeof(json),
        "{\"sw_intensity\":%d,\"ts\":%lu}",
        intensity, millis());

    if (n <= 0 || n >= (int)sizeof(json)) return;

    /* 静默发布，避免串口刷屏; 仅在强度超过阈值时print */
    if (intensity >= SW420_INTENSITY_THRESH) {
        Serial.printf("[SW420] 独立发布: %s\n", json);
    }
    mqtt_client.publish(MQTT_SW420_TOPIC, json);
}

/* ================================================================
 *  DHT11/DHT22 驱动（单总线协议，手写实现）
 *
 *  DHT11 数据格式: [湿度整数, 0, 温度整数, 0, 校验和]
 *  DHT22 数据格式: [湿度高, 湿度低, 温度高, 温度低, 校验和]
 *
 *  通过 DHT_TYPE 宏强制解析格式，避免信号不良时误判。
 *
 *  注意：ESP32 中断/调度会干扰微秒级时序，因此读取时短暂关闭中断。
 *        DATA 脚必须外部 4.7k~10k 上拉电阻，1kΩ 太弱会导致位错误。
 * ================================================================ */
static int dht_read_raw(uint8_t data[5])
{
    int i;
    uint32_t t;

    data[0] = data[1] = data[2] = data[3] = data[4] = 0;

    /* 1. 先预拉高 100ms，让 DHT 进入空闲状态 */
    pinMode(PIN_DHT11, OUTPUT);
    digitalWrite(PIN_DHT11, HIGH);
    delay(100);

    /* 2. 主机拉低 > 18ms（DHT11 与 DHT22 均兼容） */
    digitalWrite(PIN_DHT11, LOW);
    delay(20);
    digitalWrite(PIN_DHT11, HIGH);
    delayMicroseconds(30);

    /* 3. 切换为输入（上拉） */
    pinMode(PIN_DHT11, INPUT_PULLUP);
    delayMicroseconds(10);

    /* 4. 关闭中断，避免时序被 RTOS/Timer 打断 */
    noInterrupts();

    /* 5. 等待 DHT 响应: 低 80us + 高 80us */
    t = micros();
    while (digitalRead(PIN_DHT11) == HIGH) {
        if (micros() - t > 100) { interrupts(); return -1; }
    }
    t = micros();
    while (digitalRead(PIN_DHT11) == LOW) {
        if (micros() - t > 100) { interrupts(); return -1; }
    }
    t = micros();
    while (digitalRead(PIN_DHT11) == HIGH) {
        if (micros() - t > 100) { interrupts(); return -1; }
    }

    /* 6. 读取 40 位数据 */
    for (i = 0; i < 40; i++) {
        /* 每位以 50us 低电平开始 */
        t = micros();
        while (digitalRead(PIN_DHT11) == LOW) {
            if (micros() - t > 80) { interrupts(); return -1; }
        }
        /* 高电平时长: ~26us=0, ~70us=1 */
        t = micros();
        while (digitalRead(PIN_DHT11) == HIGH) {
            if (micros() - t > 100) { interrupts(); return -1; }
        }
        uint32_t hi_us = micros() - t;

        data[i / 8] <<= 1;
        if (hi_us > 40) {
            data[i / 8] |= 1;
        }
    }

    interrupts();
    return 0;
}

static int dht_read(float *temp, float *hum)
{
    int retry;
    for (retry = 0; retry < 3; retry++) {
        uint8_t data[5];
        if (dht_read_raw(data) == 0) {
            uint8_t checksum = data[0] + data[1] + data[2] + data[3];
            if (checksum == data[4]) {
#if (DHT_TYPE == 22)
                /* DHT22: 16 位数据，0.1 单位 */
                uint16_t h = ((uint16_t)data[0] << 8) | data[1];
                uint16_t t = ((uint16_t)data[2] << 8) | data[3];
                *hum  = h / 10.0f;
                *temp = ((t & 0x7FFF) / 10.0f);
                if (t & 0x8000) *temp = -*temp;
#else
                /* DHT11: 整数部分 + 小数部分 */
                *hum  = (float)data[0] + (float)data[1] * 0.1f;
                *temp = (float)data[2] + (float)data[3] * 0.1f;
#endif
                return 0;
            }
        }
        delay(2000);  /* DHT 采样间隔 >= 1s */
    }
    return -1;
}

/* ================================================================
 *  I2C 总线扫描（调试辅助）
 * ================================================================ */
static void i2c_scan(void)
{
    uint8_t addr, found = 0;
    Serial.println("[I2C]   扫描总线...");
    for (addr = 0x08; addr <= 0x77; addr++) {
        Wire.beginTransmission(addr);
        if (Wire.endTransmission() == 0) {
            Serial.printf("        设备地址 0x%02X\n", addr);
            found++;
            delay(1);
        }
    }
    if (found == 0) {
        Serial.println("        未找到任何 I2C 设备");
    } else {
        Serial.printf("        共找到 %d 个设备\n", found);
    }
}

/* ================================================================
 *  MAX30102 驱动（I2C 寄存器操作）
 * ================================================================ */
static void max_write_reg(uint8_t reg, uint8_t val)
{
    Wire.beginTransmission(MAX30102_ADDR);
    Wire.write(reg);
    Wire.write(val);
    Wire.endTransmission();
}

static uint8_t max_read_reg(uint8_t reg)
{
    Wire.beginTransmission(MAX30102_ADDR);
    Wire.write(reg);
    Wire.endTransmission(false);             /* 重复起始 */
    Wire.requestFrom((uint8_t)MAX30102_ADDR, (uint8_t)1);
    if (Wire.available()) {
        return Wire.read();
    }
    return 0;
}

static void max_read_burst(uint8_t reg, uint8_t *buf, int len)
{
    int i;
    Wire.beginTransmission(MAX30102_ADDR);
    Wire.write(reg);
    Wire.endTransmission(false);
    Wire.requestFrom((uint8_t)MAX30102_ADDR, (uint8_t)len);
    for (i = 0; i < len && Wire.available(); i++) {
        buf[i] = Wire.read();
    }
}

static int max_configure(void)
{
    /* 检查 Part ID (应为 0x15) */
    uint8_t id = max_read_reg(REG_PART_ID);
    if (id != 0x15) {
        Serial.printf("[MAX30102] Part ID=0x%02X (期望 0x15), 未检测到\n", id);
        return 0;
    }
    Serial.println("[MAX30102] 检测成功 (Part ID=0x15)");

    /* 软复位 */
    max_write_reg(REG_MODE_CONFIG, 0x40);  /* RESET */
    delay(100);       /* 等待振荡器稳定（至少 100ms） */

    /* 清除中断标志 */
    max_read_reg(REG_INTR_STATUS_1);
    max_read_reg(REG_INTR_STATUS_2);

    /* 使能 PPG_RDY 中断（bit6=1），写 0x00 表示不使能 /INT 引脚输出 */
    max_write_reg(REG_INTR_ENABLE_1, 0xC0);  /* A_FULL_EN + PPG_RDY_EN */
    max_write_reg(REG_INTR_ENABLE_2, 0x00);

    /* FIFO: 4 倍平均, 满阈值=17（32-15=17 个未读即触发 A_FULL） */
    max_write_reg(REG_FIFO_CONFIG, 0x4F);

    /* 模式: SpO2 (Red + IR) */
    max_write_reg(REG_MODE_CONFIG, 0x03);

    /* SpO2 配置:
       [7:6]=01  ADC 量程 4096nA
       [5:2]=0001 采样率 100Hz
       [1:0]=11   脉宽 411us (18-bit ADC)
       => 0b01000111 = 0x47
       有效采样率 = 100/4(平均) = 25Hz */
    max_write_reg(REG_SPO2_CONFIG, 0x47);

    /* LED 驱动电流 */
    max_write_reg(REG_LED1_PA, 0x0A);  /* Red */
    max_write_reg(REG_LED2_PA, 0x1F);  /* IR  */

    /* 清 FIFO 指针 */
    max_write_reg(REG_FIFO_WR_PTR, 0x00);
    max_write_reg(REG_OVF_COUNTER, 0x00);
    max_write_reg(REG_FIFO_RD_PTR, 0x00);

    Serial.println("[MAX30102] 配置完成");
    return 1;
}

static int max_read_hr_spo2(int32_t *hr, int8_t *hr_v,
                            int32_t *spo2, int8_t *spo2_v)
{
    int i;
    uint32_t red_buf[SAMPLE_COUNT];
    uint32_t ir_buf[SAMPLE_COUNT];
    uint8_t  fifo_buf[6];
    int      sample_ok = 0;

    for (i = 0; i < SAMPLE_COUNT; i++) {
        /* 轮询 PPG_RDY 中断 (INTR_STATUS_1 bit6) —— 带超时保护 */
        uint8_t intr = 0;
        int poll_cnt = 0;
#define MAX_POLL_TIMEOUT  500     /* 单次等待超时 500ms */
        do {
            intr = max_read_reg(REG_INTR_STATUS_1);
            delay(1);
            poll_cnt++;
            if (poll_cnt > MAX_POLL_TIMEOUT) {
                /* 超时：传感器无数据输出（可能手指移开或光路遮挡） */
                Serial.printf("\n[MAX]   采样超时 (%d/100), 已采集 %d 个样本\n",
                              i + 1, sample_ok);
                if (sample_ok > 10) {
                    /* 已有足够样本，用现有数据计算 */
                    calc_hr_spo2(ir_buf, sample_ok, red_buf,
                                 spo2, spo2_v, hr, hr_v);
                    return 0;
                }
                /* 样本太少，无法计算 */
                *hr = -999; *hr_v = 0;
                *spo2 = -999; *spo2_v = 0;
                return -1;
            }
        } while ((intr & 0x40) == 0);

        /* FIFO 每次读 6 字节: RED[23:0] + IR[23:0] */
        max_read_burst(REG_FIFO_DATA, fifo_buf, 6);
        red_buf[i] = ((uint32_t)fifo_buf[0] << 16)
                   | ((uint32_t)fifo_buf[1] << 8)
                   |  (uint32_t)fifo_buf[2];
        ir_buf[i]  = ((uint32_t)fifo_buf[3] << 16)
                   | ((uint32_t)fifo_buf[4] << 8)
                   |  (uint32_t)fifo_buf[5];
        sample_ok++;
    }

    /* 计算 HR / SpO2 */
    calc_hr_spo2(ir_buf, SAMPLE_COUNT, red_buf, spo2, spo2_v, hr, hr_v);
    return 0;
}

/* ================================================================
 *  SpO2 / 心率估计算法（C 函数实现）
 *
 *  原理:
 *    1. 均值法去直流分量
 *    2. 阈值峰值检测
 *    3. 峰间距 -> 心率
 *    4. AC/DC 比值 R -> SpO2 = 104 - 17*R
 *
 *  假设:
 *    - 有效采样率 25Hz (100Hz / 4倍平均)
 *    - 缓冲区 100 样本 = 4 秒
 * ================================================================ */

#define SAMPLE_RATE_HZ   25.0f
#define MIN_PEAK_DIST    7      /* 最小峰间距, 对应 ~214bpm */
#define MAX_PEAKS        15

static void calc_hr_spo2(uint32_t *ir_buf, int32_t n, uint32_t *red_buf,
                          int32_t *spo2, int8_t *spo2_v,
                          int32_t *hr, int8_t *hr_v)
{
    int32_t i;
    int32_t peaks[MAX_PEAKS];
    int32_t n_peaks = 0;

    /* ---- 1. 计算直流均值 ---- */
    uint32_t ir_mean = 0, red_mean = 0;
    for (i = 0; i < n; i++) {
        ir_mean  += ir_buf[i];
        red_mean += red_buf[i];
    }
    ir_mean  /= (uint32_t)n;
    red_mean /= (uint32_t)n;

    /* ---- 2. 去直流 ---- */
    int32_t ir_ac[100];
    int32_t red_ac[100];
    int32_t ir_max = 0, ir_min = 0x7FFFFFFF;
    int32_t red_max = 0, red_min = 0x7FFFFFFF;

    for (i = 0; i < n && i < 100; i++) {
        ir_ac[i]  = (int32_t)ir_buf[i]  - (int32_t)ir_mean;
        red_ac[i] = (int32_t)red_buf[i] - (int32_t)red_mean;
        if (ir_ac[i]  > ir_max)  ir_max  = ir_ac[i];
        if (ir_ac[i]  < ir_min)  ir_min  = ir_ac[i];
        if (red_ac[i] > red_max) red_max = red_ac[i];
        if (red_ac[i] < red_min) red_min = red_ac[i];
    }

    /* ---- 3. 峰值检测 ---- */
    int32_t threshold = ir_max / 3;
    if (threshold < 1) threshold = 1;

    for (i = 1; i < n - 1 && n_peaks < MAX_PEAKS; i++) {
        if (ir_ac[i] > threshold &&
            ir_ac[i] >= ir_ac[i - 1] &&
            ir_ac[i] >  ir_ac[i + 1]) {
            if (n_peaks == 0 || (i - peaks[n_peaks - 1]) >= MIN_PEAK_DIST) {
                peaks[n_peaks++] = i;
            }
        }
    }

    /* ---- 4. 心率 ---- */
    if (n_peaks >= 2) {
        int32_t span = peaks[n_peaks - 1] - peaks[0];
        if (span > 0) {
            float avg_interval = (float)span / (n_peaks - 1);
            float hr_f = 60.0f * SAMPLE_RATE_HZ / avg_interval;
            *hr = (int32_t)(hr_f + 0.5f);
            *hr_v = (*hr >= 30 && *hr <= 200) ? 1 : 0;
        } else {
            *hr = -999; *hr_v = 0;
        }
    } else {
        *hr = -999; *hr_v = 0;
    }

    /* ---- 5. 血氧 ---- */
    int32_t ir_amp  = ir_max  - ir_min;
    int32_t red_amp = red_max - red_min;

    if (ir_mean > 0 && red_mean > 0 && ir_amp > 0 && red_amp > 0) {
        /* R = (AC_red / DC_red) / (AC_ir / DC_ir) */
        float r = ((float)red_amp * (float)ir_mean)
                / ((float)ir_amp  * (float)red_mean);
        float s = 104.0f - 17.0f * r;
        if (s > 100.0f) s = 100.0f;
        if (s < 0.0f)   s = 0.0f;
        *spo2 = (int32_t)(s + 0.5f);
        *spo2_v = (*spo2 >= 70 && *spo2 <= 100) ? 1 : 0;
    } else {
        *spo2 = -999; *spo2_v = 0;
    }
}
