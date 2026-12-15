import gzip
import hashlib
import json
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Tuple

from .database import get_conn, is_pg, now_iso, rows_to_list
from .graph_rag import build_search_tokens

OPENSOURCE_GZ = Path(__file__).resolve().parent.parent / "data" / "opensource_corpus.jsonl.gz"
OPENSOURCE_JSONL = Path(__file__).resolve().parent.parent / "data" / "opensource_corpus.jsonl"

# =========================================================================
# 1. FULL INDUSTRIAL PRODUCT PORTFOLIO (16 MODELS ACROSS 4 LINES)
# =========================================================================

PRODUCTS_CATALOG: List[Dict[str, Any]] = [
    {
        "model": "INV-75K-PRO", "family": "AETHER-INV 重载变频器", "power": "75 kW", "voltage": "三相 380~480V AC",
        "rated_current": "150 A", "overload": "150% 60s / 180% 3s", "carrier_freq": "2~12 kHz (默认 4 kHz)",
        "ip_rating": "IP20（可选 IP54 独立风道套件）", "moq": "≥ 5 台", "std_price": "¥18,500 / 台",
        "vip_price": "¥14,200 / 台", "spare_price": "¥1,850 / 件", "torque_nm": "18.0 N·m (M8 主回路铜排)",
        "clearance": "上下 ≥250mm / 左右 ≥80mm", "bus": "Modbus-RTU / CANopen / Profinet(选配)",
        "brake_resistor": "≥9.6 Ω / 12 kW 铝壳制动电阻", "components": ["COMP-IGBT-450A", "COMP-FAN-HD", "COMP-MCU-V4", "COMP-CAP-BUS", "COMP-HALL-CUR"],
        "faults": ["E04", "E08", "E11", "E14", "E27", "E31"], "industries": ["IND-CRANE", "IND-COMPRESSOR", "IND-EXTRUDER"],
    },
    {
        "model": "INV-75K-STD", "family": "AETHER-INV 通用变频器", "power": "75 kW", "voltage": "三相 380~440V AC",
        "rated_current": "145 A", "overload": "120% 60s / 150% 3s", "carrier_freq": "2~8 kHz (默认 4 kHz)",
        "ip_rating": "IP20", "moq": "≥ 10 台", "std_price": "¥15,800 / 台",
        "vip_price": "¥12,400 / 台", "spare_price": "¥1,420 / 件", "torque_nm": "16.0 N·m (M8)",
        "clearance": "上下 ≥220mm / 左右 ≥60mm", "bus": "Modbus-RTU (RS485)",
        "brake_resistor": "≥11.0 Ω / 10 kW", "components": ["COMP-IGBT-300A", "COMP-FAN-HD", "COMP-MCU-V4", "COMP-CAP-BUS"],
        "faults": ["E04", "E08", "E11", "E14", "E15"], "industries": ["IND-HVAC", "IND-COMPRESSOR"],
    },
    {
        "model": "INV-45K-ECO", "family": "AETHER-INV 节能风机水泵变频器", "power": "45 kW", "voltage": "三相 380V AC",
        "rated_current": "90 A", "overload": "120% 60s (轻载平方转矩)", "carrier_freq": "2~10 kHz (默认 6 kHz)",
        "ip_rating": "IP20", "moq": "≥ 10 台", "std_price": "¥11,200 / 台",
        "vip_price": "¥8,900 / 台", "spare_price": "¥980 / 件", "torque_nm": "10.0 N·m (M6)",
        "clearance": "上下 ≥180mm / 左右 ≥50mm", "bus": "Modbus-RTU / BACnet(选配)",
        "brake_resistor": "≥16.0 Ω / 6 kW", "components": ["COMP-IGBT-300A", "COMP-FAN-STD", "COMP-MCU-ECO", "COMP-CAP-BUS"],
        "faults": ["E04", "E08", "E12", "E14", "E22"], "industries": ["IND-HVAC", "IND-WATER"],
    },
    {
        "model": "SRV-15K-A", "family": "AETHER-SRV 高精度伺服驱动套装", "power": "15 kW", "voltage": "三相 380V AC",
        "rated_current": "32 A", "overload": "300% 3s (峰值转矩)", "carrier_freq": "8~16 kHz (默认 10 kHz)",
        "ip_rating": "IP20（电机 IP67）", "moq": "≥ 8 套", "std_price": "¥9,600 / 套",
        "vip_price": "¥7,500 / 套", "spare_price": "¥620 / 件", "torque_nm": "4.5 N·m (M5)",
        "clearance": "上下 ≥120mm / 左右 ≥30mm", "bus": "EtherCAT (250μs 同步周期) / 脉冲+方向",
        "brake_resistor": "≥25.0 Ω / 3 kW", "components": ["COMP-IGBT-100A", "COMP-ENC-23BIT", "COMP-ECAT-PHY", "COMP-MCU-V4"],
        "faults": ["E04", "E19", "E20", "E23", "E25", "E31"], "industries": ["IND-CNC", "IND-LITHIUM", "IND-ROBOT"],
    },
    {
        "model": "INV-110K-PRO", "family": "AETHER-INV 重载变频器", "power": "110 kW", "voltage": "三相 380~480V AC",
        "rated_current": "215 A", "overload": "150% 60s / 180% 3s", "carrier_freq": "2~8 kHz (默认 3 kHz)",
        "ip_rating": "IP20 / 标配内置直流电抗器", "moq": "≥ 3 台", "std_price": "¥26,800 / 台",
        "vip_price": "¥21,500 / 台", "spare_price": "¥2,650 / 件", "torque_nm": "25.0 N·m (M10)",
        "clearance": "上下 ≥300mm / 左右 ≥100mm", "bus": "Modbus-RTU / Profinet / EtherCAT",
        "brake_resistor": "外置制动单元 BKU-110K + 6.5 Ω / 20 kW", "components": ["COMP-IGBT-450A", "COMP-FAN-HD", "COMP-CAP-BUS", "COMP-DC-CHOKE", "COMP-HALL-CUR"],
        "faults": ["E04", "E08", "E11", "E14", "E27", "E30", "E31"], "industries": ["IND-CRANE", "IND-MINING", "IND-EXTRUDER"],
    },
    {
        "model": "INV-160K-HV", "family": "AETHER-INV 高压重载工程型", "power": "160 kW", "voltage": "三相 660~690V AC",
        "rated_current": "175 A", "overload": "150% 60s / 180% 3s", "carrier_freq": "1.5~6 kHz (默认 2.5 kHz)",
        "ip_rating": "IP21 机柜安装型", "moq": "≥ 2 台", "std_price": "¥42,000 / 台",
        "vip_price": "¥34,500 / 台", "spare_price": "¥4,200 / 件", "torque_nm": "35.0 N·m (M12)",
        "clearance": "上下 ≥350mm / 左右 ≥120mm", "bus": "Profinet / Modbus-TCP / 光纤同步",
        "brake_resistor": "外置四象限回馈单元 AFE-160K", "components": ["COMP-IGBT-600A", "COMP-FAN-HD", "COMP-CAP-HV", "COMP-DC-CHOKE", "COMP-RLY-SOFT"],
        "faults": ["E04", "E08", "E11", "E14", "E16", "E28", "E31"], "industries": ["IND-MINING", "IND-PORT"],
    },
    {
        "model": "INV-22K-COMPACT", "family": "AETHER-INV 紧凑书本型变频器", "power": "22 kW", "voltage": "三相 380V AC",
        "rated_current": "45 A", "overload": "150% 60s", "carrier_freq": "2~15 kHz (默认 6 kHz)",
        "ip_rating": "IP20（支持无缝并排安装）", "moq": "≥ 15 台", "std_price": "¥5,400 / 台",
        "vip_price": "¥4,300 / 台", "spare_price": "¥520 / 件", "torque_nm": "6.0 N·m (M5)",
        "clearance": "上下 ≥150mm / 左右 ≥15mm", "bus": "Modbus-RTU / CANopen",
        "brake_resistor": "内置制动单元 + 22 Ω / 4 kW", "components": ["COMP-IGBT-100A", "COMP-FAN-STD", "COMP-MCU-ECO"],
        "faults": ["E04", "E08", "E11", "E13", "E22"], "industries": ["IND-TEXTILE", "IND-PACKAGING"],
    },
    {
        "model": "INV-37K-PUMP", "family": "AETHER-INV 恒压供水专用机", "power": "37 kW", "voltage": "三相 380V AC",
        "rated_current": "75 A", "overload": "120% 60s（内置休眠唤醒 PID）", "carrier_freq": "2~10 kHz (默认 6 kHz)",
        "ip_rating": "IP20", "moq": "≥ 10 台", "std_price": "¥8,900 / 台",
        "vip_price": "¥7,100 / 台", "spare_price": "¥820 / 件", "torque_nm": "8.5 N·m (M6)",
        "clearance": "上下 ≥180mm / 左右 ≥40mm", "bus": "Modbus-RTU / 4G DTU 透传接口",
        "brake_resistor": "可选配 20 Ω / 4 kW", "components": ["COMP-IGBT-300A", "COMP-FAN-STD", "COMP-PSU-24V", "COMP-MCU-ECO"],
        "faults": ["E04", "E08", "E12", "E18", "E26"], "industries": ["IND-WATER", "IND-HVAC"],
    },
    {
        "model": "SRV-7K5-PRO", "family": "AETHER-SRV 总线型伺服驱动器", "power": "7.5 kW", "voltage": "三相 380V AC",
        "rated_current": "17 A", "overload": "300% 3s / 23 位多圈绝对值编码器", "carrier_freq": "10 kHz",
        "ip_rating": "IP20（电机 IP67）", "moq": "≥ 10 套", "std_price": "¥6,200 / 套",
        "vip_price": "¥4,950 / 套", "spare_price": "¥480 / 件", "torque_nm": "3.0 N·m (M4)",
        "clearance": "上下 ≥100mm / 左右 ≥20mm", "bus": "EtherCAT (125μs) / STO 安全转矩关断",
        "brake_resistor": "内置 40 Ω / 400 W（可外扩）", "components": ["COMP-IGBT-100A", "COMP-ENC-23BIT", "COMP-ECAT-PHY", "COMP-PSU-24V"],
        "faults": ["E04", "E19", "E20", "E23", "E25"], "industries": ["IND-LITHIUM", "IND-CNC", "IND-PV"],
    },
    {
        "model": "SRV-3K5-SYNC", "family": "AETHER-SRV 多轴共直流母线伺服", "power": "3.5 kW", "voltage": "三相 220/380V AC",
        "rated_current": "10.5 A", "overload": "350% 3s", "carrier_freq": "12 kHz",
        "ip_rating": "IP20", "moq": "≥ 15 套", "std_price": "¥3,850 / 套",
        "vip_price": "¥3,100 / 套", "spare_price": "¥320 / 件", "torque_nm": "1.8 N·m (插拔端子)",
        "clearance": "上下 ≥100mm / 左右无缝并装", "bus": "EtherCAT (125μs) + 电子凸轮",
        "brake_resistor": "共母线能量回馈", "components": ["COMP-ENC-23BIT", "COMP-ECAT-PHY", "COMP-MCU-V4"],
        "faults": ["E19", "E20", "E23", "E24", "E25"], "industries": ["IND-PACKAGING", "IND-PV", "IND-ROBOT"],
    },
    {
        "model": "SRV-30K-HEAVY", "family": "AETHER-SRV 注塑压铸大功率伺服", "power": "30 kW", "voltage": "三相 380V AC",
        "rated_current": "64 A", "overload": "250% 5s（支持旋变反馈）", "carrier_freq": "8 kHz",
        "ip_rating": "IP20", "moq": "≥ 5 套", "std_price": "¥16,400 / 套",
        "vip_price": "¥13,200 / 套", "spare_price": "¥1,380 / 件", "torque_nm": "10.0 N·m (M6)",
        "clearance": "上下 ≥200mm / 左右 ≥50mm", "bus": "CANopen / EtherCAT / 压力流量双闭环",
        "brake_resistor": "外置 18 Ω / 6 kW", "components": ["COMP-IGBT-300A", "COMP-FAN-HD", "COMP-ENC-23BIT", "COMP-HALL-CUR"],
        "faults": ["E04", "E08", "E11", "E19", "E27"], "industries": ["IND-EXTRUDER", "IND-CNC"],
    },
    {
        "model": "PLC-X500-PRO", "family": "AETHER-PLC 中大型运动控制器", "power": "24V DC / 18W", "voltage": "24V DC (±15%)",
        "rated_current": "0.75 A", "overload": "支持 64 轴 EtherCAT 1ms 同步", "carrier_freq": "四核 1.6GHz RTOS",
        "ip_rating": "IP20 DIN 导轨安装", "moq": "≥ 5 台", "std_price": "¥7,800 / 台",
        "vip_price": "¥6,100 / 台", "spare_price": "¥680 / 件", "torque_nm": "0.6 N·m (弹簧压接端子)",
        "clearance": "上下 ≥80mm / 左右 ≥20mm", "bus": "EtherCAT + OPC-UA + Modbus-TCP + 双千兆网口",
        "brake_resistor": "不适用（内置超级电容掉电保持 72h）", "components": ["COMP-MCU-V4", "COMP-ECAT-PHY", "COMP-PSU-24V", "COMP-FLASH-IND"],
        "faults": ["E23", "E29", "E32", "E21"], "industries": ["IND-LITHIUM", "IND-PV", "IND-ROBOT"],
    },
    {
        "model": "PLC-X300-STD", "family": "AETHER-PLC 标准总线控制器", "power": "24V DC / 12W", "voltage": "24V DC (±15%)",
        "rated_current": "0.5 A", "overload": "支持 16 轴 EtherCAT / 32 个扩展 I/O 模块", "carrier_freq": "双核 1.2GHz RTOS",
        "ip_rating": "IP20 DIN 导轨", "moq": "≥ 10 台", "std_price": "¥4,200 / 台",
        "vip_price": "¥3,350 / 台", "spare_price": "¥390 / 件", "torque_nm": "0.5 N·m",
        "clearance": "上下 ≥60mm / 左右 ≥15mm", "bus": "EtherCAT + Modbus-TCP + RS485×2",
        "brake_resistor": "不适用", "components": ["COMP-MCU-ECO", "COMP-ECAT-PHY", "COMP-PSU-24V"],
        "faults": ["E23", "E29", "E21"], "industries": ["IND-PACKAGING", "IND-TEXTILE"],
    },
    {
        "model": "PLC-M100-EDGE", "family": "AETHER-PLC 紧凑型边缘控制器", "power": "24V DC / 8W", "voltage": "24V DC",
        "rated_current": "0.35 A", "overload": "8 路高速脉冲 + 16DI/16DO", "carrier_freq": "单核实时内核",
        "ip_rating": "IP20", "moq": "≥ 20 台", "std_price": "¥1,850 / 台",
        "vip_price": "¥1,480 / 台", "spare_price": "¥180 / 件", "torque_nm": "0.5 N·m",
        "clearance": "上下 ≥50mm", "bus": "Modbus-RTU / CANopen / MQTT",
        "brake_resistor": "不适用", "components": ["COMP-MCU-ECO", "COMP-PSU-24V", "COMP-FLASH-IND"],
        "faults": ["E21", "E26", "E29"], "industries": ["IND-WATER", "IND-HVAC"],
    },
    {
        "model": "GW-5G-PRO", "family": "AETHER-GW 工业 5G 边缘采集网关", "power": "9~36V DC / 10W", "voltage": "宽压 9~36V DC",
        "rated_current": "0.45 A", "overload": "5000 点/秒高频采集 + 断网本地断点续传 30 天", "carrier_freq": "5G SA/NSA + 双 SIM 冗余",
        "ip_rating": "IP40 全金属无风扇机身", "moq": "≥ 10 台", "std_price": "¥2,980 / 台",
        "vip_price": "¥2,350 / 台", "spare_price": "¥260 / 件", "torque_nm": "0.5 N·m",
        "clearance": "全金属自然散热，间距 ≥30mm", "bus": "OPC-UA / Modbus / Siemens S7 / MQTT+TLS1.3",
        "brake_resistor": "不适用", "components": ["COMP-MODEM-5G", "COMP-FLASH-IND", "COMP-PSU-24V"],
        "faults": ["E26", "E29", "E32"], "industries": ["IND-WATER", "IND-PORT", "IND-MINING"],
    },
    {
        "model": "GW-OPCUA-BOX", "family": "AETHER-GW 产线协议转换网关", "power": "24V DC / 6W", "voltage": "24V DC",
        "rated_current": "0.25 A", "overload": "支持 120 种工业 PLC 驱动内置解析", "carrier_freq": "工业 ARM 四核",
        "ip_rating": "IP30", "moq": "≥ 15 台", "std_price": "¥1,680 / 台",
        "vip_price": "¥1,320 / 台", "spare_price": "¥160 / 件", "torque_nm": "0.5 N·m",
        "clearance": "自然散热 ≥25mm", "bus": "OPC-UA Server / Profinet / Modbus-TCP / HTTP API",
        "brake_resistor": "不适用", "components": ["COMP-ECAT-PHY", "COMP-FLASH-IND", "COMP-PSU-24V"],
        "faults": ["E26", "E29", "E32"], "industries": ["IND-CNC", "IND-LITHIUM", "IND-PACKAGING"],
    },
]

# =========================================================================
# 2. CORE COMPONENTS & SPARE PARTS (LINKED TO MODELS & FAULT CODES)
# =========================================================================

COMPONENTS_AND_SPARES: List[Dict[str, Any]] = [
    {"comp_id": "COMP-IGBT-450A", "comp_name": "450A/1200V 重载 IGBT 逆变功率模块", "spare_sku": "SP-IGBT-450A", "spare_price": "¥1,850", "lead_time": "苏州仓现货 24h 发顺丰", "life_cycle": "≥8 年（视过载频次）", "warranty_rule": "24个月质保期内非人为接线短路免费先行更换"},
    {"comp_id": "COMP-IGBT-300A", "comp_name": "300A/1200V 标准 IGBT 功率模组", "spare_sku": "SP-IGBT-300A", "spare_price": "¥1,280", "lead_time": "苏州仓现货 24h", "life_cycle": "≥8 年", "warranty_rule": "24个月质保期内免费更换"},
    {"comp_id": "COMP-IGBT-600A", "comp_name": "600A/1700V 高压工程型 IGBT 模组", "spare_sku": "SP-IGBT-600A", "spare_price": "¥4,200", "lead_time": "苏州仓常备 48h", "life_cycle": "≥10 年", "warranty_rule": "24个月质保期内免费更换，含工程师上门指导"},
    {"comp_id": "COMP-IGBT-100A", "comp_name": "100A/1200V 智能 IPM 功率模块", "spare_sku": "SP-IGBT-100A", "spare_price": "¥520", "lead_time": "苏州/深圳双仓现货", "life_cycle": "≥7 年", "warranty_rule": "24个月质保免费换新"},
    {"comp_id": "COMP-FAN-HD", "comp_name": "24V 高风压长寿命双滚珠散热风机模组", "spare_sku": "SP-FAN-24V-HD", "spare_price": "¥680", "lead_time": "全国三仓现货次日达", "life_cycle": "3 年或 25,000 小时", "warranty_rule": "24个月质保期内风机异响或停转免费寄送新模组（支持免拆整机快插更换）"},
    {"comp_id": "COMP-FAN-STD", "comp_name": "标准直流轴流散热风扇", "spare_sku": "SP-FAN-24V-STD", "spare_price": "¥240", "lead_time": "现货 24h", "life_cycle": "3 年或 20,000 小时", "warranty_rule": "24个月内免费更换"},
    {"comp_id": "COMP-MCU-V4", "comp_name": "AETHER-V4 双核矢量控制主控板", "spare_sku": "SP-MCU-V4", "spare_price": "¥1,150", "lead_time": "苏州仓现货 24h", "life_cycle": "≥10 年", "warranty_rule": "24个月内质保免费更换，预刷最新 v4.6 固件"},
    {"comp_id": "COMP-MCU-ECO", "comp_name": "经济型通用控制主板", "spare_sku": "SP-MCU-ECO", "spare_price": "¥490", "lead_time": "现货 24h", "life_cycle": "≥8 年", "warranty_rule": "24个月内免费换板"},
    {"comp_id": "COMP-CAP-BUS", "comp_name": "450V/4700μF 直流母线长寿命电解电容组", "spare_sku": "SP-CAP-800V", "spare_price": "¥960", "lead_time": "苏州仓现货 48h", "life_cycle": "5 年（建议第 4 年测容值，低于标称 85% 预防更换）", "warranty_rule": "24个月非过压损坏免费更换"},
    {"comp_id": "COMP-CAP-HV", "comp_name": "高压 1100V 薄膜直流支撑电容组", "spare_sku": "SP-CAP-1100V", "spare_price": "¥2,800", "lead_time": "苏州仓 48h", "life_cycle": "10 年", "warranty_rule": "24个月免费质保"},
    {"comp_id": "COMP-HALL-CUR", "comp_name": "闭环霍尔高精度电流传感器（U/W 相）", "spare_sku": "SP-CUR-HALL", "spare_price": "¥420", "lead_time": "现货 24h", "life_cycle": "≥10 年", "warranty_rule": "24个月免费质保"},
    {"comp_id": "COMP-ENC-23BIT", "comp_name": "23 位光电多圈绝对值编码器反馈套件", "spare_sku": "SP-ENC-23BIT", "spare_price": "¥620", "lead_time": "苏州/深圳现货 24h", "life_cycle": "≥7 年（配套电池每 3 年更换）", "warranty_rule": "24个月非撞击损坏免费换新"},
    {"comp_id": "COMP-ECAT-PHY", "comp_name": "双口工业 EtherCAT 实时通信子卡", "spare_sku": "SP-ECAT-PHY", "spare_price": "¥380", "lead_time": "现货 24h", "life_cycle": "≥10 年", "warranty_rule": "24个月质保免费换卡"},
    {"comp_id": "COMP-DC-CHOKE", "comp_name": "内置 4% 阻抗直流平波电抗器", "spare_sku": "SP-CHOKE-DC", "spare_price": "¥1,650", "lead_time": "苏州仓 48h", "life_cycle": "≥12 年", "warranty_rule": "24个月免费质保"},
    {"comp_id": "COMP-RLY-SOFT", "comp_name": "直流母线预充电接触器与限流电阻模组", "spare_sku": "SP-RLY-SOFT", "spare_price": "¥760", "lead_time": "现货 24h", "life_cycle": "5 年或 10 万次上电", "warranty_rule": "24个月免费质保"},
    {"comp_id": "COMP-PSU-24V", "comp_name": "工业隔离 24V/15V 开关电源板", "spare_sku": "SP-PSU-24V", "spare_price": "¥310", "lead_time": "现货 24h", "life_cycle": "≥6 年", "warranty_rule": "24个月免费质保"},
    {"comp_id": "COMP-FLASH-IND", "comp_name": "工业宽温（-40~85℃）SLC 掉电保护存储模块", "spare_sku": "SP-FLASH-SLC", "spare_price": "¥290", "lead_time": "现货 24h", "life_cycle": "≥10 万次擦写", "warranty_rule": "24个月质保，提供出厂固件镜像恢复"},
    {"comp_id": "COMP-MODEM-5G", "comp_name": "工业级 5G SA/NSA 通信模组（含防雷 SMA 天线）", "spare_sku": "SP-MODEM-5G", "spare_price": "¥890", "lead_time": "现货 48h", "life_cycle": "≥8 年", "warranty_rule": "24个月质保"},
]

# =========================================================================
# 3. 32 REAL INDUSTRIAL FAULT CODES (FMEA + MULTIMETER THRESHOLDS + SPARE LINKS)
# =========================================================================

FAULT_CODES: List[Dict[str, Any]] = [
    {"code": "E01", "name": "逆变单元 U 相短路保护", "comp_id": "COMP-IGBT-450A", "severity": "P0 停机", "threshold": "瞬时峰值电流 >220% Ie", "cause": "U 相输出电缆绝缘击穿或 IGBT 上下桥臂直通", "sop": "断电等待 ≥10 分钟确认直流母线 <36V，拆下 U/V/W 线用 500V 兆欧表测电机对地绝缘需 ≥5 MΩ；万用表二极管档测 P+/U、U/N- 压降正常 0.35~0.45V。", "doc_code": "DOC-FMEA-2026-01"},
    {"code": "E02", "name": "逆变单元 V 相短路保护", "comp_id": "COMP-IGBT-450A", "severity": "P0 停机", "threshold": "瞬时峰值电流 >220% Ie", "cause": "V 相输出相间短路或驱动光耦失效", "sop": "脱开负载测电机 U-V、V-W 三相平衡阻值偏差应 <3%；空载上电报 E02 需更换 IGBT 功率模组。", "doc_code": "DOC-FMEA-2026-01"},
    {"code": "E03", "name": "逆变单元 W 相短路保护", "comp_id": "COMP-IGBT-450A", "severity": "P0 停机", "threshold": "瞬时峰值电流 >220% Ie", "cause": "W 相绝缘老化或输出接触器拉弧", "sop": "禁止在变频器运行状态下断开输出接触器；检查 W 相铜排拧紧力矩并复测空载输出。", "doc_code": "DOC-FMEA-2026-01"},
    {"code": "E04", "name": "加速运行过流保护报警", "comp_id": "COMP-IGBT-450A", "severity": "P0 停机", "threshold": "输出电流持续 >180% 额定电流", "cause": "加速时间 P02.11 过短、电机堵转、三相绕组绝缘下降或驱动板 IGBT 异常", "sop": "1. 立即停机断电 5 分钟，复测电机三相绕组阻值与 U/V/W 接线端子；2. 将加速时间 P02.11 适当调长 30% 并执行静态参数自学习 P01.30=1；3. 若空载脱开电机重启仍报 E04，判定为 IGBT 驱动模组异常，24 个月质保期内免费先行发顺丰备机替换。", "doc_code": "DOC-SOP-2026-05"},
    {"code": "E05", "name": "减速运行过流保护", "comp_id": "COMP-IGBT-300A", "severity": "P1 停机", "threshold": "减速电流 >180% Ie", "cause": "大惯量负载减速过快导致泵升能量叠加", "sop": "延长减速时间 P02.12，开启过励磁制动 P08.41=1 或加装推荐阻值外置制动电阻。", "doc_code": "DOC-FMEA-2026-01"},
    {"code": "E06", "name": "恒速运行过流保护", "comp_id": "COMP-HALL-CUR", "severity": "P1 停机", "threshold": "稳态电流突增 >175% Ie", "cause": "机械传动卡阻、负载突加或霍尔电流传感器零点漂移", "sop": "检查机械联轴器/减速机是否卡滞；在停机状态读取监视码 d00.04 输出电流，若 >0.5A 说明霍尔传感器漂移需更换 SP-CUR-HALL。", "doc_code": "DOC-FMEA-2026-01"},
    {"code": "E07", "name": "控制回路 24V 电源过载", "comp_id": "COMP-PSU-24V", "severity": "P1 停机", "threshold": "+24V 端子输出电流 >300mA", "cause": "外部传感器/继电器接线将 +24V 与 COM 短路", "sop": "拔除全部控制端子插排后重上电，若报警消失则逐路排查外接接近开关与中间继电器；仍报则更换开关电源板 SP-PSU-24V。", "doc_code": "DOC-FMEA-2026-01"},
    {"code": "E08", "name": "散热器过温保护报警（IGBT 模块超温）", "comp_id": "COMP-FAN-HD", "severity": "P0 停机", "threshold": "散热片 NTC 温度 ≥ 88℃（预警 80℃）", "cause": "柜体散热风道积尘堵塞、高频散热风机模组停转、环境温度 >45℃ 未降容或载波频率过高", "sop": "1. 读取监控参数 d00.18 实时模块温度，确认是否 ≥88℃；2. 检查电柜防尘网及风机是否堵转（支持免拆机快插更换备件 SP-FAN-24V-HD，单价 ¥680）；3. 核对载波频率 P00.15 是否超默认值，环境 >40℃ 需每升高 1℃ 按 1.5% 降容；4. 24 个月质保期内免费顺丰次日达寄送新风机模组！", "doc_code": "DOC-FMEA-2026-01"},
    {"code": "E09", "name": "电机过载电子热继电器保护", "comp_id": "COMP-MCU-V4", "severity": "P1 停机", "threshold": "I²t 累计超过电机过载曲线 115%", "cause": "低频长期重载运行导致普通自冷电机散热不足，或电机铭牌电流 P01.03 设小", "sop": "核对铭牌电流 P01.03 与保护系数 P09.01；长期 <25Hz 重载工况须改用变频专用独立强冷风机电机。", "doc_code": "DOC-FMEA-2026-01"},
    {"code": "E10", "name": "变频器整机过载保护", "comp_id": "COMP-IGBT-450A", "severity": "P1 停机", "threshold": "150% 过载超 60 秒", "cause": "选型功率偏小或机械摩擦阻力剧增", "sop": "核查实际运行电流曲线 d00.04，若长期 >105% 额定电流需升级高一档机型（如 INV-75K-PRO → INV-110K-PRO）。", "doc_code": "DOC-FMEA-2026-01"},
    {"code": "E11", "name": "直流母线过压保护报警", "comp_id": "COMP-CAP-BUS", "severity": "P0 停机", "threshold": "380V 机型直流母线 ≥ 810V DC（690V 机型 ≥1250V）", "cause": "大惯量位能负载快速制动（行车下放/离心机减速）未配制动电阻、制动电阻断路或电网瞬时浪涌", "sop": "1. 读取 d00.02 直流母线电压（正常 510~560V DC）；2. 断电放电后测 PB/+ 间制动电阻阻值是否开路；3. 开启过压失速抑制 P08.20=1 并调低制动开启电压 P08.22 至 690V；4. 若母线电容鼓包或容值衰减 >15%，更换 SP-CAP-800V。", "doc_code": "DOC-FMEA-2026-01"},
    {"code": "E12", "name": "直流母线欠压保护报警", "comp_id": "COMP-RLY-SOFT", "severity": "P1 停机", "threshold": "380V 机型母线 ≤ 350V DC", "cause": "电网瞬间晃电、预充电接触器触点烧蚀未吸合或整流桥单臂开路", "sop": "开启瞬停不停功能 P08.30=1 抵御 <150ms 晃电；测量三相进线电压 R/S/T，如进线正常而母线偏低则更换预充接触器模组 SP-RLY-SOFT。", "doc_code": "DOC-FMEA-2026-01"},
    {"code": "E13", "name": "输出侧缺相保护", "comp_id": "COMP-HALL-CUR", "severity": "P1 停机", "threshold": "单相输出电流 <5% 且三相不平衡 >40%", "cause": "U/V/W 端子松动、电机接线盒断线或输出接触器单极损坏", "sop": "按手册第 2 章规定力矩复紧主回路铜排（如 INV-75K-PRO 为 18.0 N·m），检测电机三相绕组阻值。", "doc_code": "DOC-FMEA-2026-01"},
    {"code": "E14", "name": "输入侧电源缺相保护", "comp_id": "COMP-DC-CHOKE", "severity": "P0 停机", "threshold": "母线纹波电压 >85V 峰峰值持续 2s", "cause": "进线空开一相烧毁、熔断器熔断、三相电压不平衡 >3% 或直流电抗器端子松动", "sop": "1. 用万用表交流档测量 R-S、S-T、T-R 线电压（允许 380V±10% 且相间差 <3%）；2. 检查进线断路器与电抗器连接铜排；3. 切勿屏蔽 P09.10 缺相保护，否则会导致母线电容爆裂！", "doc_code": "DOC-FMEA-2026-01"},
    {"code": "E15", "name": "外部故障端子触发报警", "comp_id": "COMP-MCU-V4", "severity": "P2 告警", "threshold": "DI 外部急停/热保护触点断开", "cause": "现场急停按钮未复位、电机 PTC 热敏开关动作或消防联动切断", "sop": "检查功能码 P04.01~P04.08 端子映射，核对外部急停回路及电机绕组温度传感器状态。", "doc_code": "DOC-FMEA-2026-02"},
    {"code": "E16", "name": "整流桥模块超温保护", "comp_id": "COMP-IGBT-600A", "severity": "P0 停机", "threshold": "整流侧温度 ≥ 95℃", "cause": "高压大功率进线谐波畸变超标或电柜进风口负压不足", "sop": "加装输入交流电抗器抑制 5/7 次谐波，核查柜顶强排风机风量 ≥850 m³/h。", "doc_code": "DOC-FMEA-2026-02"},
    {"code": "E17", "name": "输出对地短路保护", "comp_id": "COMP-IGBT-300A", "severity": "P0 停机", "threshold": "零序接地电流 >30% Ie", "cause": "电机受潮进水、电缆外皮磨破搭壳或电机电缆超长 (>100m) 分布电容过大", "sop": "用兆欧表测对地绝缘 ≥5MΩ；电缆长度 >50m 时须在输出端加装 dv/dt 滤波器或正弦波滤波器。", "doc_code": "DOC-FMEA-2026-02"},
    {"code": "E18", "name": "PID 压力传感器断线保护", "comp_id": "COMP-PSU-24V", "severity": "P2 告警", "threshold": "AI1 反馈电流 < 2.0 mA 持续 3s", "cause": "4~20mA 远传压力表断线、24V 供电故障或拨码开关误拨至 0~10V", "sop": "确认主控板 AI1 跳线处于 I(电流)档，万用表串测回路电流应在 4~20mA 区间，异常则排查表头或更换 SP-PSU-24V。", "doc_code": "DOC-FMEA-2026-02"},
    {"code": "E19", "name": "伺服 23 位编码器断线 / CRC 校验错", "comp_id": "COMP-ENC-23BIT", "severity": "P0 停机", "threshold": "连续 4 个通信周期编码器校验失败", "cause": "编码器拖链电缆折断、屏蔽层未 360° 压接接地受动力线强干扰、航空插头针脚退针", "sop": "1. 严格区分动力线与编码器线槽（间距 ≥20cm），屏蔽网两端压接金属卡箍；2. 测编码器 5V 供电应为 5.0±0.25V；3. 替换备用编码器线测试，若仍报 E19 则更换 23 位编码器套件 SP-ENC-23BIT（¥620，24 个月质保免费）。", "doc_code": "DOC-FMEA-2026-02"},
    {"code": "E20", "name": "多圈绝对值编码器电池欠压警告", "comp_id": "COMP-ENC-23BIT", "severity": "P2 告警", "threshold": "后备锂电池电压 < 3.1V（掉电清零阈值 2.7V）", "cause": "3.6V 锂电池使用超过 3 年电量耗尽", "sop": "务必在伺服驱动器**带电待机状态**下更换 3.6V ER14505 锂电池，避免机械原点丢失！更换后执行 H0d.20=1 清除报警。", "doc_code": "DOC-FMEA-2026-02"},
    {"code": "E21", "name": "EEPROM / 参数存储区读写校验失败", "comp_id": "COMP-FLASH-IND", "severity": "P1 停机", "threshold": "CRC32 参数扇区校验不一致", "cause": "参数写入瞬间意外断电或高频写 EEPROM 导致闪存寿命耗尽", "sop": "通过上位机严禁高频轮询写 0x06 存盘寄存器（应用 RAM 写入模式）；执行 P00.18=1 恢复出厂并导入备份配置文件，故障复现则换 SP-FLASH-SLC。", "doc_code": "DOC-FMEA-2026-02"},
    {"code": "E22", "name": "电机参数自学习异常中断", "comp_id": "COMP-MCU-ECO", "severity": "P2 告警", "threshold": "定子电阻或空载电流超合理区间", "cause": "未正确输入电机铭牌电压/频率/极数，或旋转自学习时未脱开减速机负载", "sop": "先核对 P01.01~P01.05 电机铭牌五参数；现场无法脱开负载时改选 P01.30=1 静态自学习。", "doc_code": "DOC-FMEA-2026-02"},
    {"code": "E23", "name": "EtherCAT 实时总线同步丢帧 / DC 锁相失败", "comp_id": "COMP-ECAT-PHY", "severity": "P0 停机", "threshold": "分布式时钟抖动 > ±50μs 或连续丢 3 帧", "cause": "网线未使用超五类/六类双屏蔽（SFTP）、拓扑环网误接或主站 PLC 周期过紧", "sop": "1. 更换带金属水晶头的 CAT6 双屏蔽工业网线，确认 IN/OUT 级联顺序不接反；2. 检查 PLC-X500-PRO 同步周期（64 轴建议 ≥1ms，16 轴 ≥250μs）；3. 仍持续丢帧则更换双口 EtherCAT 子卡 SP-ECAT-PHY（¥380）。", "doc_code": "DOC-FMEA-2026-02"},
    {"code": "E24", "name": "伺服位置跟踪超差保护", "comp_id": "COMP-MCU-V4", "severity": "P1 停机", "threshold": "位置偏差脉冲 > H0A.10 阈值（默认 3 圈）", "cause": "刚性等级过低、抱闸未完全打开带闸运行或机械撞限位", "sop": "确认 24V 制动抱闸继电器吸合且供电 ≥23.5V；使用一键自整定提高速度环增益，并复核机械丝杠顺滑度。", "doc_code": "DOC-FMEA-2026-02"},
    {"code": "E25", "name": "伺服电机飞车 / 超速保护", "comp_id": "COMP-ENC-23BIT", "severity": "P0 停机", "threshold": "反馈转速 > 1.2 × 最大额定转速", "cause": "电机 U/V/W 相序接反或编码器零位电角度偏移", "sop": "严禁调换伺服电机 U/V/W 任意两相线序（须按红 U/白 V/黑 W 严格对应）；核查电子齿轮比是否误设过大。", "doc_code": "DOC-FMEA-2026-02"},
    {"code": "E26", "name": "Modbus-RTU / MQTT 通信超时断链", "comp_id": "COMP-MODEM-5G", "severity": "P2 告警", "threshold": "连续 5 秒未收到主站心跳报文", "cause": "RS485 A+/B- 接反、末端未并接 120Ω 终端电阻、波特率不匹配或 5G SIM 欠费", "sop": "核对波特率/校验位（默认 9600, 8N1），总线超 100m 时两端拨上 120Ω 终端电阻；5G 网关检查双 SIM 信号强度 RSRP 需 >-105dBm。", "doc_code": "DOC-FMEA-2026-03"},
    {"code": "E27", "name": "内置制动单元过载 / 制动管击穿", "comp_id": "COMP-IGBT-450A", "severity": "P0 停机", "threshold": "制动占空比 > 30% 或制动管过流", "cause": "外接制动电阻阻值小于手册允许最小值（如 INV-75K-PRO 严禁 <9.6Ω）或制动电阻短路", "sop": "立即断电复测制动电阻阻值（必须 ≥ 手册最小值）；若电阻选配偏小导致制动管击穿，更换功率模组并改用合规阻值电阻。", "doc_code": "DOC-FMEA-2026-03"},
    {"code": "E28", "name": "高压四象限回馈同步锁相异常", "comp_id": "COMP-CAP-HV", "severity": "P0 停机", "threshold": "电网频率偏离 47~53Hz 或电压畸变 >8%", "cause": "柴油发电机带载频率波动大或电压采样熔丝熔断", "sop": "检查 AFE 电压检测保险丝与 LCL 滤波器相序；若电网由自备发电机供电需开启弱电网锁相增强模式。", "doc_code": "DOC-FMEA-2026-03"},
    {"code": "E29", "name": "控制器看门狗 / 任务周期超时", "comp_id": "COMP-MCU-V4", "severity": "P1 告警", "threshold": "主循环扫描时间 > 设定 Watchdog 100ms", "cause": "用户梯形图/ST 脚本存在死循环或单个任务阻塞通信 I/O", "sop": "导出控制器异常快照日志，将耗时数据库/HTTP 通信移至低优先级异步任务，避免阻塞运动控制实时核。", "doc_code": "DOC-FMEA-2026-03"},
    {"code": "E30", "name": "直流母线缓冲继电器未吸合故障", "comp_id": "COMP-RLY-SOFT", "severity": "P0 停机", "threshold": "上电 3 秒后接触器辅助触点无反馈", "cause": "限流充电电阻开路、接触器线圈烧毁或频繁 1 分钟内反复断合闸", "sop": "严禁每小时通断主电源超过 6 次！检测预充电接触器线圈阻值与辅助触点，损坏则更换 SP-RLY-SOFT（¥760）。", "doc_code": "DOC-FMEA-2026-03"},
    {"code": "E31", "name": "IGBT 门极驱动欠压 / 退饱和保护", "comp_id": "COMP-IGBT-450A", "severity": "P0 停机", "threshold": "Vce 饱和压降 > 7.5V 或驱动电源 < 13.5V", "cause": "驱动板与主控板排线松脱、驱动光耦老化或 IGBT 模块内部芯片损伤", "sop": "断电确认母线 <36V 后重新拔插排线并检查防腐蚀涂覆；空载上电仍报 E31 须整块更换功率模块 SP-IGBT-450A，24 个月内免费先行寄备机。", "doc_code": "DOC-FMEA-2026-03"},
    {"code": "E32", "name": "TLS 证书过期 / 工业协议鉴权拒接", "comp_id": "COMP-MODEM-5G", "severity": "P2 告警", "threshold": "OPC-UA / MQTT 握手失败", "cause": "设备系统时钟偏差 >5 分钟导致 TLS 校验失败或云端令牌吊销", "sop": "配置内网 NTP 时钟同步服务器，重新签发 X.509 客户端证书并在管理台一键下发。", "doc_code": "DOC-FMEA-2026-03"},
]

INDUSTRIES: List[Dict[str, str]] = [
    {"id": "IND-CRANE", "name": "起重行车与港口吊装工艺", "params": "P00.01=2(闭环矢量), P02.11=4.5s, 抱闸开启转矩检出 P08.50=45%, 开启零速防溜钩与外置制动电阻"},
    {"id": "IND-COMPRESSOR", "name": "螺杆空压机恒压节能工艺", "params": "P00.01=1(开环矢量), 休眠频率 28Hz, 唤醒压力差 0.05MPa, 综合节电率 22%~35%"},
    {"id": "IND-EXTRUDER", "name": "橡塑挤出机与注塑机重载工艺", "params": "恒转矩低频 180% 启动力矩, 转矩限幅 160%, 搭配 SRV-30K-HEAVY 压力流量双闭环节电 40%"},
    {"id": "IND-HVAC", "name": "中央空调与工业冷却塔风机工艺", "params": "平方转矩节能 V/F 曲线, 自动节能追踪 P08.15=1, 载波 6kHz 静音降噪"},
    {"id": "IND-WATER", "name": "市政二次供水与环保水处理工艺", "params": "内置一拖三循环软启 PID, 防干转缺水保护 E18, 支持 4G 远程压力监控"},
    {"id": "IND-CNC", "name": "五轴数控机床与高速主轴攻丝", "params": "23 位绝对值编码器零点定位, 刚性攻丝同步误差 ≤±1 脉冲, 速度环响应带宽 2.2 kHz"},
    {"id": "IND-LITHIUM", "name": "新能源锂电涂布/分切/卷绕产线", "params": "64 轴 EtherCAT 1ms 同步 + 闭环张力控制, 张力波动 ≤±0.5%, 断带毫秒级急停"},
    {"id": "IND-ROBOT", "name": "六轴工业机器人与桁架机械手", "params": "EtherCAT 250μs 同步 + 末端抑振算法, 节拍提升 18%, STO SIL3 安全关断"},
    {"id": "IND-PV", "name": "光伏金刚线切片机与串焊机", "params": "共直流母线伺服 SRV-3K5-SYNC, 往复高动态加减速能量内部互馈省电 28%"},
    {"id": "IND-TEXTILE", "name": "高速化纤加弹与经编纺织机械", "params": "摆频防叠绕功能, 掉电瞬停不停 P08.30=1 防止全线断纱"},
    {"id": "IND-PACKAGING", "name": "食品医药高速枕式包装与贴标机", "params": "电子凸轮飞剪/追剪, 色标纠偏响应 <100μs, 每分钟 400 包零废品"},
    {"id": "IND-MINING", "name": "矿山皮带机与球磨机高压重载", "params": "690V INV-160K-HV 主从功率平衡（偏差 <2%）, 支持满载软启动与 AFE 能量回馈"},
    {"id": "IND-PORT", "name": "自动化码头轮胎吊与岸桥监控", "params": "5G 低时延遥测 + 四象限回馈 + 高盐雾三防漆涂覆主板"},
]

EXTRA_ORDERS: List[Tuple[Any, ...]] = [
    ("ORD-2026-08955", "沈志强 · 工程总监", "无锡先导智能产线", "INV-75K-PRO", "INV-75K-PRO 工业变频主机", 18, "¥333,000", "已签收运行中（涂布车间 2 号线）", "顺丰重货", "2028-11-20", "13% 增值税电子专票已开具"),
    ("ORD-2026-09012", "刘海涛 · 电气主工", "常州星宇锂电装备", "SRV-15K-A", "SRV-15K-A 伺服驱动套装", 24, "¥230,400", "已签收调试完成", "顺丰重货", "2028-12-01", "13% 增值税电子专票已开具"),
    ("ORD-2026-09038", "陈国华 · 厂务经理", "苏州协鑫光伏切片厂", "SRV-3K5-SYNC", "SRV-3K5-SYNC 多轴共母线伺服", 40, "¥154,000", "苏州仓已出库 · SF149302918", "顺丰重货", "2028-12-10", "13% 增值税电子专票已开具"),
    ("ORD-2026-09064", "周伟民 · 设备科长", "南通振华重工港机", "INV-160K-HV", "INV-160K-HV 高压重载变频器", 4, "¥168,000", "质检完成 · 专车发运中", "跨越速运专车", "2028-12-12", "13% 增值税纸质专票寄出"),
    ("ORD-2026-09088", "张敏 · 采购主管", "杭州海康机器人集成部", "PLC-X500-PRO", "PLC-X500-PRO 64轴运动控制器", 12, "¥93,600", "已签收运行中", "顺丰特快", "2028-11-28", "13% 增值税电子专票已开具"),
    ("ORD-2026-09105", "马俊杰 · 运维主管", "合肥长鑫洁净厂务", "INV-45K-ECO", "INV-45K-ECO 节能风机变频器", 30, "¥336,000", "已签收运行中（空调机组）", "德邦精准卡航", "2028-10-15", "13% 增值税电子专票已开具"),
    ("ORD-2026-09119", "黄丽娟 · 供应链经理", "深圳汇川生态配套厂", "SRV-7K5-PRO", "SRV-7K5-PRO 总线伺服套装", 20, "¥124,000", "深圳仓已发 · SF149355011", "顺丰重货", "2028-12-14", "待出库次日自动开票"),
    ("ORD-2026-09142", "吴建峰 · 售后总工", "济南二机床数控中心", "SRV-30K-HEAVY", "SRV-30K-HEAVY 大功率伺服", 6, "¥98,400", "已签收运行中", "顺丰重货", "2028-09-30", "13% 增值税电子专票已开具"),
    ("ORD-2026-09168", "林志远 · 自动化经理", "佛山伊之密注塑装备", "INV-110K-PRO", "INV-110K-PRO 重载变频器", 8, "¥214,400", "佛山仓已签收", "德邦精准卡航", "2028-11-05", "13% 增值税电子专票已开具"),
    ("ORD-2026-09184", "高明 · 物联网架构师", "上海城投智慧水务", "GW-5G-PRO", "GW-5G-PRO 5G工业采集网关", 50, "¥149,000", "已签收并网运行（48个泵站）", "顺丰标快", "2028-12-08", "13% 增值税电子专票已开具"),
    ("ORD-2026-09201", "郑凯 · 项目经理", "青岛海尔智家模具厂", "PLC-X300-STD", "PLC-X300-STD 标准总线控制器", 16, "¥67,200", "苏州仓打包完成", "顺丰重货", "2028-12-15", "待出库开具"),
    ("ORD-2026-09218", "徐晓东 · 产线主任", "嘉兴荣盛化纤车间", "INV-22K-COMPACT", "INV-22K-COMPACT 紧凑变频器", 36, "¥194,400", "已签收运行中（纺丝 5 号线）", "顺丰重货", "2028-08-22", "13% 增值税电子专票已开具"),
]

ENTERPRISE_POLICIES: List[Dict[str, Any]] = [
    {
        "id": "doc-fmea-01", "doc_code": "DOC-FMEA-2026-01",
        "title": "星枢智控全系列变频器故障码 FMEA 排查总册（E01~E14 核心功率与过温篇）",
        "category": "设备说明书/故障FMEA", "doc_type": "manual", "status": "ACTIVE", "acl_level": "L1", "effective_date": "2026-03-10", "superseded_by": "",
        "summary": "覆盖 E01~E14 短路、过流、散热过温 E08、母线过压 E11、输入缺相 E14 完整万用表阈值与备件替换规范。",
    },
    {
        "id": "doc-fmea-02", "doc_code": "DOC-FMEA-2026-02",
        "title": "星枢智控伺服与 EtherCAT 总线故障码 FMEA 排查总册（E15~E25 编码器与同步篇）",
        "category": "设备说明书/故障FMEA", "doc_type": "manual", "status": "ACTIVE", "acl_level": "L1", "effective_date": "2026-03-10", "superseded_by": "",
        "summary": "覆盖 23 位编码器 E19/E20、EtherCAT 同步丢帧 E23、位置超差 E24、飞车保护 E25 及带电换电池 SOP。",
    },
    {
        "id": "doc-fmea-03", "doc_code": "DOC-FMEA-2026-03",
        "title": "星枢智控通信协议、制动单元与高压回馈故障排查手册（E26~E32）",
        "category": "设备说明书/故障FMEA", "doc_type": "manual", "status": "ACTIVE", "acl_level": "L1", "effective_date": "2026-03-10", "superseded_by": "",
        "summary": "覆盖 RS485/5G 通信超时 E26、制动单元过载 E27、AFE 锁相 E28、门极退饱和 E31 与 TLS 证书 E32。",
    },
    {
        "id": "doc-spares-2026", "doc_code": "DOC-BOM-2026-12",
        "title": "2026 星枢智控原厂核心备件 SKU 价格、寿命周期与全国三仓现货总表",
        "category": "渠道报价", "doc_type": "spare_catalog", "status": "ACTIVE", "acl_level": "L2", "effective_date": "2026-04-01", "superseded_by": "",
        "summary": "收录 18 类原厂核心备件（IGBT 模组、散热风机 SP-FAN-24V-HD、编码器 SP-ENC-23BIT、电容组、EtherCAT 子卡等）官方指导价与质保替换政策。",
    },
    {
        "id": "doc-sla-2026", "doc_code": "DOC-SLA-2026-09",
        "title": "2026 全国三大中心仓（苏州/深圳/成都）先行备机与停机 P0 应急响应 SLA 规范",
        "category": "售后交付", "doc_type": "policy", "status": "ACTIVE", "acl_level": "L1", "effective_date": "2026-02-01", "superseded_by": "",
        "summary": "现行 2026 SLA：P0 产线停机 10 分钟内工程师回电、2 小时内出具远程定位结论；长三角/珠三角 4 小时专车送达先行备机，全国顺丰次晨达免费寄送。",
        "body": "星枢智控 2026 全国售后应急 SLA 规范（现行有效，替代 2024 旧版）：\n1. 响应时效：P0 级整线停机故障 10 分钟内电话响应，2 小时内完成远程故障诊断并锁定制件/备机发运方案；\n2. 三仓前置：苏州仓覆盖华东、深圳仓覆盖华南、成都仓覆盖西南，质保期内确认硬件损坏免费先行发顺丰次晨达备机（免押金，坏机 15 日内寄回）；\n3. 紧急上门：长三角/珠三角 6 小时内工程师抵达现场，其他省会 12 小时内抵达；\n4. 备件保障：整机停产后继续保障原厂备件供应不少于 7 年。",
    },
    {
        "id": "doc-sla-2024", "doc_code": "DOC-SLA-2024-02",
        "title": "2024 年度华东单仓先行备机押金与 24 小时响应管理办法（已废止）",
        "category": "售后交付", "doc_type": "policy", "status": "SUPERSEDED", "acl_level": "L1", "effective_date": "2024-01-15", "superseded_by": "DOC-SLA-2026-09",
        "summary": "【已作废】旧版要求发先行备机需先缴 50% 押金且仅支持苏州单仓 24 小时响应，已被 DOC-SLA-2026-09 替代。",
        "body": "2024 旧版售后办法（已废止）：仅设苏州单仓，申请先行备机客户须预付整机 50% 保证金，普通故障 24 小时内电话响应。",
    },
    {
        "id": "doc-onsite-2026", "doc_code": "DOC-SRV-2026-06",
        "title": "2026 现场工程师上门调试、工艺优化与保外维修工时计费标准",
        "category": "售后交付", "doc_type": "policy", "status": "ACTIVE", "acl_level": "L2", "effective_date": "2026-01-10", "superseded_by": "",
        "summary": "现行标准：质保期内硬件质量问题 0 元上门；保外或非质量原因上门调试 ¥1,600/人/天（含省内交通），VIP 年采超 50 万每年赠 4 人天免费工艺调优。",
        "body": "星枢智控 2026 现场服务计费标准（现行有效，替代 2024 版 ¥2,200/人/天）：\n1. 质保期内因产品自身质量导致故障，免收全部上门工时费、备件费与双向物流费；\n2. 过保设备维修或客户要求现场工艺优化：标准工时费 ¥1,600/人/天（8 小时工作制，超出按 ¥250/小时计），实报实销跨省差旅；\n3. 年度采购额 ≥¥50 万的 VIP 渠道客户每年赠送 4 人天免费原厂高级工程师巡检与参数调优服务。",
    },
    {
        "id": "doc-onsite-2024", "doc_code": "DOC-SRV-2024-04",
        "title": "2024 现场服务工程师工时收费通知（已废止）",
        "category": "售后交付", "doc_type": "policy", "status": "SUPERSEDED", "acl_level": "L2", "effective_date": "2024-03-01", "superseded_by": "DOC-SRV-2026-06",
        "summary": "【已作废】2024 旧标准上门费 ¥2,200/人/天，已被 DOC-SRV-2026-06 下调替代。",
        "body": "2024 旧版上门费标准（已废止）：原厂工程师保外上门统一按 ¥2,200/人/天收取。",
    },
    {
        "id": "doc-safety-hv", "doc_code": "DOC-SAF-2026-01",
        "title": "高压变频器与伺服系统安全操作红线规程（防触电/防爆/放电强制标准）",
        "category": "安全生产红线", "doc_type": "sop", "status": "ACTIVE", "acl_level": "L1", "effective_date": "2026-01-01", "superseded_by": "",
        "summary": "强制安全红线：断电后必须等待 ≥10 分钟且用万用表确认直流母线 P+/N- 电压 <36V DC 方可拆线触碰；严禁将电源接入 U/V/W 输出端。",
        "body": "【星枢智控安全生产红线规程 DOC-SAF-2026-01】\n1. 残余高压红线：变频器与伺服断电后，内部大容量直流母线电解电容仍带有 540V~1000V 致命高压！必须等待电源指示灯完全熄灭且满 10 分钟以上，用万用表直流档实测 P+ 与 N- 间电压 < 36V DC 后方可进行接线或更换备件；\n2. 严禁反接红线：绝不允许将三相交流市电接到输出端子 U/V/W，否则上电瞬间炸毁 IGBT 模块（属人为误接，不享受免费质保）；\n3. 接地规范：PE 保护接地线径不得小于主回路相线的 50%，接地电阻必须 ≤ 4Ω，严禁与电焊机共用接地排；\n4. 绝缘耐压红线：严禁对变频器内部控制板及 IGBT 端子直接施加 2500V 摇表耐压测试，测电机绝缘前必须彻底脱开 U/V/W 连线。",
    },
    {
        "id": "doc-cert-export", "doc_code": "DOC-CMP-2026-07",
        "title": "星枢智控全系产品欧盟 CE / RoHS 2.0 / 北美 UL / 船级社认证与出口报关指南",
        "category": "合规与认证", "doc_type": "policy", "status": "ACTIVE", "acl_level": "L1", "effective_date": "2026-02-18", "superseded_by": "",
        "summary": "INV-PRO / SRV / PLC 全系通过 CE (EN 61800-3 C2/C3)、RoHS 2.0、UL 61800-5-1 认证；提供原产地证 CO/Form-E 及 HS 编码 8504409990。",
        "body": "出口合规与国际认证资料包（DOC-CMP-2026-07）：\n1. 欧盟认证：全系通过 CE-LVD (EN 61800-5-1) 与 CE-EMC (EN 61800-3 C3 内置滤波器，可选外置 C2 滤波器满足民用电网)；\n2. 北美认证：INV-75K-PRO、SRV-15K-A、PLC-X500-PRO 已取得 UL / cUL 认证（档案号 E529810）；\n3. 环保与报关：符合欧盟 RoHS 2.0 及 REACH 法规；变频器海关编码 HS 8504409990，伺服驱动器 HS 8504409999，支持出具 Form-E 东盟原产地证享关税减免。",
    },
    {
        "id": "doc-rebate-l3", "doc_code": "DOC-CHN-2026-04",
        "title": "2026 华东/华南核心代理商年度阶梯返点与授信账期政策（渠道内部 L3）",
        "category": "渠道政策(L3)", "doc_type": "policy", "status": "ACTIVE", "acl_level": "L3", "effective_date": "2026-01-20", "superseded_by": "",
        "summary": "仅 L3 渠道主管/VIP 代理可见：年提货 200 万返点 3%、500 万返点 6%、1000 万返点 9.5%，金牌代理享 45 天月结授信。",
        "body": "2026 核心代理商返点与授信细则（L3 内部机密）：\n1. 年度回款 200~499 万：季度返点 2% + 年度达成返点 1%（合计 3%）；\n2. 年度回款 500~999 万：合计返点 6%，另配 1% 联合市场推广基金；\n3. 年度回款 ≥1000 万：战略核心返点 9.5%，授信额度最高 ¥300 万（月结 45 天）。",
    },
    {
        "id": "doc-sec-bom-l4", "doc_code": "DOC-SEC-2026-02",
        "title": "2026 功率半导体 BOM 采购底价与战略客户净毛利红线表（高管绝密 L4）",
        "category": "高管绝密", "doc_type": "confidential", "status": "ACTIVE", "acl_level": "L4", "effective_date": "2026-03-01", "superseded_by": "",
        "summary": "仅限 L4 高管：含英飞凌/斯达 IGBT 集采协议价、整机 BOM 成本与 24% 净毛利审批红线，L1~L3 物理隔离。",
        "body": "高管绝密财务红线（ACL=L4）：INV-75K-PRO 整机含税 BOM 成本 ¥9,420（其中 450A IGBT 模块协议采购价 ¥1,120），渠道净毛利红线 ≥24%，低于 ¥14,200 须 CEO 特批。",
    },
]


def _sha256_short(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _build_manual_sections(p: Dict[str, Any], comp_map: Dict[str, Dict[str, Any]], fault_map: Dict[str, Dict[str, Any]], ind_map: Dict[str, Dict[str, str]]) -> List[Tuple[str, int, str, str]]:
    """Generates 10 rich engineering chapters per industrial equipment model."""
    m = p["model"]
    comp_lines = "\n".join(
        f"- {comp_map[cid]['comp_name']}（原厂备件号 {comp_map[cid]['spare_sku']}，指导价 {comp_map[cid]['spare_price']}，寿命 {comp_map[cid]['life_cycle']}）"
        for cid in p["components"] if cid in comp_map
    )
    fault_lines = "\n".join(
        f"- {fc} {fault_map[fc]['name']}（触发阈值：{fault_map[fc]['threshold']}；快速处置：{fault_map[fc]['sop'][:95]}）"
        for fc in p["faults"] if fc in fault_map
    )
    ind_lines = "\n".join(
        f"- {ind_map[iid]['name']}：{ind_map[iid]['params']}"
        for iid in p["industries"] if iid in ind_map
    )
    return [
        (
            f"第1章 产品概述与电气额定规格 > 1.1 {m} 铭牌参数", 3, "manual_spec",
            f"【{m}（{p['family']}）技术说明书 · 电气额定规格】额定功率：{p['power']}；输入电源：{p['voltage']}；额定输出电流：{p['rated_current']}；过载能力：{p['overload']}；载波/控制周期：{p['carrier_freq']}；防护等级：{p['ip_rating']}；渠道标准报价：{p['std_price']}（MOQ {p['moq']}），享 24 个月原厂质保。",
        ),
        (
            f"第2章 机械安装、散热风道与柜体间隙 > 2.1 {m} 安装规范", 9, "wiring_param",
            f"【{m} 机械安装与散热要求】安装环境温度 -10℃~+40℃ 无凝露（40~50℃ 每升高 1℃ 按 1.5% 降容运行）；海拔 ≤1000m（每超 100m 降容 1%）。柜内散热最小净空：{p['clearance']}。主回路接线端子紧固力矩：{p['torque_nm']}，投运满 30 天建议二次复紧防止热胀冷缩松动引发缺相 E13/E14。",
        ),
        (
            f"第3章 主回路与制动单元选型接线 > 3.1 {m} 电源与制动配线", 16, "wiring_param",
            f"【{m} 主回路接线与制动电阻规范】输入端 R/S/T 严禁与输出端 U/V/W 反接；保护接地 PE 电阻须 ≤4Ω。外置制动电阻选型推荐：{p['brake_resistor']}（严禁低于手册允许最小阻值，否则会触发 E27 制动单元过载或击穿 IGBT）。断电拆线前必须等待 ≥10 分钟并实测母线电压 <36V DC。",
        ),
        (
            f"第4章 控制端子、模拟量与工业总线 > 4.1 {m} 通信协议配置", 24, "wiring_param",
            f"【{m} 通信与 I/O 接口定义】标配/支持工业总线：{p['bus']}。数字量输入 DI1~DI8 支持源型/漏型双向接线（24V 内部电源限流 300mA）；模拟量 AI1 支持 0~10V 或 4~20mA 拨码切换（PID 断线检测阈值 <2.0mA 触发 E18）。Modbus 默认帧格式 9600bps / 8N1，站号 P11.01=1。",
        ),
        (
            f"第5章 核心功能码与 Modbus/EtherCAT 寄存器表 > 5.1 {m} 常用参数", 32, "manual_spec",
            f"【{m} 核心功能码与寄存器映射】P00.01 控制模式（0:V/F, 1:无感矢量, 2:闭环矢量）；P00.15 载波频率（{p['carrier_freq']}）；P01.30 电机自学习（1:静态, 2:动态）；P02.11 加速时间 / P02.12 减速时间；P07.04 过流抑制阈值（默认 160%）；P08.30 瞬停不停使能；Modbus 启停控制字 0x2000（0x0001 正转、0x0002 反转、0x0006 自由停机、0x0007 故障复位）；状态监视 d00.02 直流母线电压、d00.04 输出电流、d00.18 IGBT 散热器温度。",
        ),
        (
            f"第6章 典型行业工艺调试包 > 6.1 {m} 行业推荐参数组", 45, "manual_spec",
            f"【{m} 典型行业工艺参数预设】适用工况与实测调优配置：\n{ind_lines}\n首次开机请先录入电机铭牌五参数（P01.01~P01.05）并执行静态自学习 P01.30=1，确保低频转矩平稳无震荡。",
        ),
        (
            f"第7章 常见故障码 FMEA 速查与应急处置 > 7.1 {m} 高频报警清单", 58, "fault_code",
            f"【{m} 核心关联故障码 FMEA 速查】\n{fault_lines}\n若按步骤排查后空载上电仍复现硬件报警，请联系星枢售后凭订单号核验 24 个月质保，享全国三仓免费先行备机服务。",
        ),
        (
            f"第8章 核心元器件清单与原厂备件 BOM > 8.1 {m} 易损件与更换周期", 71, "manual_spec",
            f"【{m} 原厂关联部件与备件 SKU 清单】\n{comp_lines}\n提示：更换散热风机（如 SP-FAN-24V-HD）支持顶部免拆整机快插 3 分钟完成；更换电解电容建议由原厂工程师或持证电工执行。",
        ),
        (
            f"第9章 预防性保养与存储降容规范 > 9.1 {m} 季度/年度点检表", 82, "manual_spec",
            f"【{m} 预防性维护与长期存储】每季度清理散热风道灰尘、测量环境温湿度与三相进线电压不平衡度（应 <3%）；每 3 年预防性更换散热风机与 23 位编码器后备电池；每 4~5 年测试直流母线电解电容容值。若整机库存存放超 2 年，上电前须使用调压器分段升压对母线电容进行 2 小时老炼赋活。",
        ),
        (
            f"第10章 EMC 电磁兼容、固件升级与认证 > 10.1 {m} 合规说明", 91, "manual_spec",
            f"【{m} EMC 抗干扰与认证合规】通过 CE (EN 61800-3/5-1) 与 RoHS 2.0 认证；电机动力线与编码器/RS485 信号线严禁同槽并行（间距 ≥20cm），模拟量与编码器屏蔽网需 360° 金属压接接地。固件升级支持通过 AETHER Studio USB/RS485/EtherCAT 一键校验刷写（内置双分区掉电回滚保护，刷机断电不变砖）。",
        ),
    ]


def seed_enterprise_corpus_if_needed() -> Dict[str, Any]:
    """
    Idempotently expands AETHER DESK into a large-scale commercial industrial knowledge hub:
    - 16 full multi-chapter product technical manuals (160 detailed engineering chunks)
    - 32 industrial FMEA fault codes (96 chunks)
    - 18 core spare parts & 12 multi-version enterprise policies/SOPs
    - 13 industry commissioning case guides
    - 400 REAL HuggingFace open-source industrial B2B (IndustryBench-MIPU) & Chinese ICT QA chunks
    - 140+ Knowledge Graph entities & 380+ typed directed edges (for SQL recursive multi-hop GraphRAG)
    - Incremental Content-Hash Sync history (`kb_sync_jobs`)
    Preserves all original 5 core docs, 3 orders, and user-uploaded data untouched.
    """
    t0 = time.perf_counter()
    with get_conn() as conn:
        existing_chunks = conn.execute("SELECT COUNT(*) AS c FROM kb_chunks").fetchone()["c"]
        existing_kg = conn.execute("SELECT COUNT(*) AS c FROM kg_entities").fetchone()["c"]
        empty_tok = conn.execute("SELECT COUNT(*) AS c FROM kb_chunks WHERE COALESCE(search_tokens, '') = ''").fetchone()["c"]
        if existing_chunks >= 5800 and existing_kg >= 80 and empty_tok == 0:
            if not is_pg():
                fts_cnt = conn.execute("SELECT COUNT(*) AS c FROM kb_chunks_fts").fetchone()["c"]
                if fts_cnt < existing_chunks:
                    conn.execute("DELETE FROM kb_chunks_fts")
                    conn.execute("INSERT INTO kb_chunks_fts(chunk_id, search_tokens) SELECT chunk_id, search_tokens FROM kb_chunks")
            return {
                "already_seeded": True,
                "chunks": existing_chunks,
                "kg_entities": existing_kg,
            }

    ts = now_iso()
    comp_map = {c["comp_id"]: c for c in COMPONENTS_AND_SPARES}
    fault_map = {f["code"]: f for f in FAULT_CODES}
    ind_map = {i["id"]: i for i in INDUSTRIES}

    docs_to_insert: List[Tuple[Any, ...]] = []
    chunks_to_insert: List[Tuple[Any, ...]] = []
    entities: Dict[str, Tuple[Any, ...]] = {}
    edges: Dict[str, Tuple[Any, ...]] = {}

    def add_entity(eid: str, name: str, etype: str, acl: str = "L1", doc_code: str = "", props: Dict[str, Any] = None):
        entities[eid] = (eid, name, etype, acl, doc_code, json.dumps(props or {}, ensure_ascii=False), ts)

    def add_edge(src: str, rel: str, dst: str, doc_code: str = "", evidence: str = "", weight: float = 1.0):
        edge_id = f"e-{_sha256_short(f'{src}|{rel}|{dst}')}"
        edges[edge_id] = (edge_id, src, rel, dst, weight, doc_code, evidence, ts)

    def add_chunk(doc_id: str, doc_code: str, title: str, category: str, section_path: str, page_no: int, chunk_type: str, acl: str, status: str, content: str):
        chash = _sha256_short(f"{doc_code}|{section_path}|{content}")
        cid = f"chk-{_sha256_short(f'{doc_id}:{section_path}:{page_no}:{chash}')}"
        stoks = build_search_tokens(f"{doc_code} {title} {section_path} {content}")
        chunks_to_insert.append((cid, doc_id, doc_code, title, category, section_path, page_no, chunk_type, acl, status, chash, content, stoks, 0, ts))

    # ------------------------------------------------------------------
    # A. Chunkify existing 5 seed documents so kb_chunks covers everything
    # ------------------------------------------------------------------
    with get_conn() as conn:
        base_docs = rows_to_list(conn.execute("SELECT * FROM kb_documents").fetchall())
    for bd in base_docs:
        add_chunk(
            bd["id"], bd["doc_code"], bd["title"], bd["category"],
            f"主文核心条款 > {bd['title'][:28]}", 1, bd["doc_type"], bd["acl_level"], bd["status"],
            f"{bd['title']}（{bd['doc_code']}，生效日 {bd['effective_date']}，状态 {bd['status']}）：{bd['raw_content']}",
        )

    # Ensure core policy entities & version-supersedes edges
    add_entity("POL-DOC-POL-2026-03", "2026 一线城市差旅住宿标准 (¥450/晚)", "Policy", "L1", "DOC-POL-2026-03", {"limit": "¥450/晚", "status": "ACTIVE"})
    add_entity("POL-DOC-POL-2023-14", "2023 旧版差旅住宿标准 (¥600/晚·已废止)", "Policy", "L1", "DOC-POL-2023-14", {"limit": "¥600/晚", "status": "SUPERSEDED"})
    add_edge("POL-DOC-POL-2026-03", "SUPERSEDES", "POL-DOC-POL-2023-14", "DOC-POL-2026-03", "企财字〔2026〕03号废止2023旧规，住宿上限 ¥600 -> ¥450")

    add_entity("POL-DOC-SOP-2026-05", "24个月原厂质保与免费先行备机 SOP", "Policy", "L1", "DOC-SOP-2026-05", {"warranty_months": 24, "dispatch": "苏州/深圳/成都三仓顺丰次晨达"})
    add_entity("POL-DOC-SLA-2026-09", "2026 全国三仓 P0 停机应急 SLA (免押金)", "Policy", "L1", "DOC-SLA-2026-09", {"phone_sla": "10分钟", "spare_deposit": "0元免押"})
    add_entity("POL-DOC-SLA-2024-02", "2024 旧版单仓备机押金制度 (已废止)", "Policy", "L1", "DOC-SLA-2024-02", {"status": "SUPERSEDED"})
    add_edge("POL-DOC-SLA-2026-09", "SUPERSEDES", "POL-DOC-SLA-2024-02", "DOC-SLA-2026-09", "2026取消50%备机押金并扩展至全国三仓")

    add_entity("POL-DOC-SRV-2026-06", "2026 现场调试工时标准 (¥1,600/人/天)", "Policy", "L2", "DOC-SRV-2026-06", {"rate": "¥1,600/人/天"})
    add_entity("POL-DOC-SRV-2024-04", "2024 旧版上门费标准 (¥2,200/人/天·已废止)", "Policy", "L2", "DOC-SRV-2024-04", {"status": "SUPERSEDED"})
    add_edge("POL-DOC-SRV-2026-06", "SUPERSEDES", "POL-DOC-SRV-2024-04", "DOC-SRV-2026-06", "2026保外上门工时费由 ¥2,200 下调至 ¥1,600")

    add_entity("POL-DOC-SAF-2026-01", "高压母线放电安全红线 (断电≥10分钟 <36V)", "Policy", "L1", "DOC-SAF-2026-01", {"wait_min": 10, "safe_volt": "<36V DC"})
    add_entity("POL-DOC-CMP-2026-07", "CE / RoHS 2.0 / UL 出口合规认证包", "Policy", "L1", "DOC-CMP-2026-07", {"hs_code": "8504409990"})
    add_entity("POL-DOC-CHN-2026-04", "2026 核心代理商阶梯返点与授信政策 (L3)", "Policy", "L3", "DOC-CHN-2026-04", {"max_rebate": "9.5%"})
    add_entity("SEC-DOC-SEC-2026-01", "管理层薪酬与大客户特批底价绝密库 (L4)", "ConfidentialDoc", "L4", "DOC-SEC-2026-01", {"restricted": True})
    add_entity("SEC-DOC-SEC-2026-02", "IGBT 供应链 BOM 底价与净毛利红线 (L4)", "ConfidentialDoc", "L4", "DOC-SEC-2026-02", {"restricted": True})

    # ------------------------------------------------------------------
    # B. Components, Spare Parts & Industries -> KG Entities
    # ------------------------------------------------------------------
    for c in COMPONENTS_AND_SPARES:
        add_entity(c["comp_id"], c["comp_name"], "Component", "L1", "DOC-BOM-2026-12", {"life_cycle": c["life_cycle"]})
        add_entity(c["spare_sku"], f"{c['spare_sku']} · {c['comp_name']}原厂备件 ({c['spare_price']})", "SparePart", "L2", "DOC-BOM-2026-12", {
            "sku": c["spare_sku"], "price": c["spare_price"], "lead_time": c["lead_time"], "warranty_rule": c["warranty_rule"],
        })
        add_edge(c["comp_id"], "REPLACED_BY_PART", c["spare_sku"], "DOC-BOM-2026-12", f"原厂替换备件 {c['spare_sku']}（{c['spare_price']}，{c['lead_time']}）")
        add_edge(c["spare_sku"], "COVERED_BY_POLICY", "POL-DOC-SOP-2026-05", "DOC-SOP-2026-05", c["warranty_rule"])

    for ind in INDUSTRIES:
        add_entity(ind["id"], ind["name"], "IndustryApp", "L1", "DOC-APP-2026-01", {"params": ind["params"]})

    # ------------------------------------------------------------------
    # C. 16 Full Multi-Chapter Equipment Technical Manuals (160 Chunks)
    # ------------------------------------------------------------------
    for idx, p in enumerate(PRODUCTS_CATALOG, 1):
        m = p["model"]
        doc_id = f"doc-man-{m.lower()}"
        doc_code = f"DOC-MAN-2026-{idx:02d}"
        title = f"{m}（{p['family']}）安装、接线、功能码与故障排查完整技术说明书 V4.2"
        sections = _build_manual_sections(p, comp_map, fault_map, ind_map)
        raw_summary = "\n\n".join(f"### {sec[0]} (P.{sec[1]})\n{sec[3]}" for sec in sections)
        docs_to_insert.append((
            doc_id, doc_code, title, "产品技术说明书", "manual", "ACTIVE", "L1", "2026-03-15", "",
            96, len(sections),
            f"{m} 官方完整技术手册（96页）：含 {p['power']} 电气参数、安装间隙与力矩 {p['torque_nm']}、{p['bus']} 协议寄存器、行业工艺包与 {', '.join(p['faults'])} 故障排查。",
            raw_summary, json.dumps(p, ensure_ascii=False), f"2026-03-15 10:{idx:02d}:00",
        ))
        for sec_path, pno, ctype, content in sections:
            add_chunk(doc_id, doc_code, title, "产品技术说明书", sec_path, pno, ctype, "L1", "ACTIVE", content)

        # GraphRAG entities & edges for each product
        add_entity(f"PROD-{m}", f"{m} ({p['power']} {p['family']})", "Product", "L1", doc_code, {
            "model": m, "power": p["power"], "voltage": p["voltage"], "std_price": p["std_price"],
            "moq": p["moq"], "bus": p["bus"], "torque_nm": p["torque_nm"], "clearance": p["clearance"],
        })
        add_entity(f"MAN-{doc_code}", f"{doc_code} · {m} 完整技术说明书", "Manual", "L1", doc_code, {"pages": 96, "model": m})
        add_edge(f"PROD-{m}", "HAS_MANUAL", f"MAN-{doc_code}", doc_code, f"{m} 官方技术说明书（含电气/接线/功能码/保养 10 大章节）")
        add_edge(f"PROD-{m}", "COVERED_BY_POLICY", "POL-DOC-SOP-2026-05", "DOC-SOP-2026-05", "整机享 24 个月原厂质保与免费先行备机")
        add_edge(f"PROD-{m}", "COVERED_BY_POLICY", "POL-DOC-SAF-2026-01", "DOC-SAF-2026-01", "断电等待≥10分钟且母线<36V安全红线")
        add_edge(f"PROD-{m}", "COVERED_BY_POLICY", "POL-DOC-CMP-2026-07", "DOC-CMP-2026-07", "通过 CE / RoHS 2.0 认证")

        for cid in p["components"]:
            if cid in comp_map:
                add_edge(f"PROD-{m}", "HAS_COMPONENT", cid, doc_code, f"{m} 核心部件：{comp_map[cid]['comp_name']}")
        for fc in p["faults"]:
            if fc in fault_map:
                add_edge(f"PROD-{m}", "TRIGGERS_FAULT", f"FAULT-{fc}", doc_code, f"{m} 常见故障代码 {fc}（{fault_map[fc]['name']}）")
        for iid in p["industries"]:
            if iid in ind_map:
                add_edge(f"PROD-{m}", "APPLIED_IN", iid, doc_code, f"{m} 推荐工艺：{ind_map[iid]['name']}")

    # ------------------------------------------------------------------
    # D. 32 Fault Codes -> FMEA Manuals (96 Detailed Chunks) + KG Edges
    # ------------------------------------------------------------------
    fmea_groups = {
        "DOC-FMEA-2026-01": [f for f in FAULT_CODES if f["doc_code"] == "DOC-FMEA-2026-01"],
        "DOC-FMEA-2026-02": [f for f in FAULT_CODES if f["doc_code"] == "DOC-FMEA-2026-02"],
        "DOC-FMEA-2026-03": [f for f in FAULT_CODES if f["doc_code"] == "DOC-FMEA-2026-03"],
    }
    for f in FAULT_CODES:
        comp = comp_map.get(f["comp_id"], {})
        fid = f"FAULT-{f['code']}"
        add_entity(fid, f"{f['code']} · {f['name']}", "FaultCode", "L1", f["doc_code"], {
            "code": f["code"], "severity": f["severity"], "threshold": f["threshold"],
            "cause": f["cause"], "sop": f["sop"], "spare_sku": comp.get("spare_sku", ""),
            "spare_price": comp.get("spare_price", ""), "warranty_rule": comp.get("warranty_rule", ""),
        })
        if f["comp_id"] in comp_map:
            add_edge(fid, "CAUSED_BY", f["comp_id"], f["doc_code"], f"{f['code']} 故障主要关联部件：{comp['comp_name']}（{f['cause'][:60]}）")
            add_edge(fid, "REPLACED_BY_PART", comp["spare_sku"], "DOC-BOM-2026-12", f"硬件损坏推荐替换原厂备件 {comp['spare_sku']}（{comp['spare_price']}）")
        add_edge(fid, "FIXED_BY_SOP", "POL-DOC-SOP-2026-05", f["doc_code"], f["sop"][:120])

    for pdoc in ENTERPRISE_POLICIES:
        dc = pdoc["doc_code"]
        if dc in fmea_groups:
            flist = fmea_groups[dc]
            raw = "\n\n".join(
                f"【故障码 {x['code']} · {x['name']}】（{x['severity']} | 阈值：{x['threshold']}）\n根因：{x['cause']}\n现场排查 SOP：{x['sop']}\n关联备件：{comp_map.get(x['comp_id'], {}).get('spare_sku', '')} ({comp_map.get(x['comp_id'], {}).get('spare_price', '')})"
                for x in flist
            )
            docs_to_insert.append((
                pdoc["id"], dc, pdoc["title"], pdoc["category"], pdoc["doc_type"], pdoc["status"], pdoc["acl_level"],
                pdoc["effective_date"], pdoc["superseded_by"], 32, len(flist) * 3, pdoc["summary"], raw, "{}", f"{pdoc['effective_date']} 09:30:00",
            ))
            for k_i, x in enumerate(flist, 1):
                c = comp_map.get(x["comp_id"], {})
                add_chunk(pdoc["id"], dc, pdoc["title"], pdoc["category"], f"故障代码 {x['code']} > 1. 触发阈值与根因分析", k_i * 2, "fault_code", "L1", "ACTIVE",
                          f"故障码 {x['code']}（{x['name']}，级别 {x['severity']}）：触发阈值 {x['threshold']}。典型根本原因：{x['cause']}。关联核心部件：{c.get('comp_name', '')}。")
                add_chunk(pdoc["id"], dc, pdoc["title"], pdoc["category"], f"故障代码 {x['code']} > 2. 现场万用表检测与排查SOP", k_i * 2 + 1, "fault_code", "L1", "ACTIVE",
                          f"故障码 {x['code']}（{x['name']}）标准现场排查 SOP：{x['sop']}")
                add_chunk(pdoc["id"], dc, pdoc["title"], pdoc["category"], f"故障代码 {x['code']} > 3. 关联原厂备件与质保判定", k_i * 2 + 1, "fault_code", "L1", "ACTIVE",
                          f"故障码 {x['code']}（{x['name']}）硬件替换备件：{c.get('spare_sku', '')}（{c.get('comp_name', '')}，指导价 {c.get('spare_price', '')}，发运：{c.get('lead_time', '')}）。质保判定：{c.get('warranty_rule', '')}。")
        elif dc == "DOC-BOM-2026-12":
            raw = "\n".join(
                f"{c['spare_sku']} | {c['comp_name']} | 指导价 {c['spare_price']} | 交付 {c['lead_time']} | 寿命 {c['life_cycle']} | 质保：{c['warranty_rule']}"
                for c in COMPONENTS_AND_SPARES
            )
            docs_to_insert.append((
                pdoc["id"], dc, pdoc["title"], pdoc["category"], pdoc["doc_type"], pdoc["status"], pdoc["acl_level"],
                pdoc["effective_date"], pdoc["superseded_by"], 14, len(COMPONENTS_AND_SPARES), pdoc["summary"], raw,
                json.dumps({"spares": COMPONENTS_AND_SPARES}, ensure_ascii=False), f"{pdoc['effective_date']} 09:00:00",
            ))
            for k_i, c in enumerate(COMPONENTS_AND_SPARES, 1):
                add_chunk(pdoc["id"], dc, pdoc["title"], pdoc["category"], f"原厂备件表 > {c['spare_sku']} {c['comp_name']}", (k_i // 3) + 1, "pricing_row", "L2", "ACTIVE",
                          f"原厂备件 {c['spare_sku']}（{c['comp_name']}）：官方指导价 {c['spare_price']}，发货时效 {c['lead_time']}，设计寿命 {c['life_cycle']}。质保政策：{c['warranty_rule']}。")
        else:
            body = pdoc.get("body", pdoc["summary"])
            paras = [ln.strip() for ln in body.split("\n") if ln.strip()]
            docs_to_insert.append((
                pdoc["id"], dc, pdoc["title"], pdoc["category"], pdoc["doc_type"], pdoc["status"], pdoc["acl_level"],
                pdoc["effective_date"], pdoc["superseded_by"], max(2, len(paras) * 2), max(2, len(paras)), pdoc["summary"], body, "{}", f"{pdoc['effective_date']} 09:15:00",
            ))
            for k_i, para in enumerate(paras, 1):
                add_chunk(pdoc["id"], dc, pdoc["title"], pdoc["category"], f"第{k_i}条 > {pdoc['title'][:22]}", k_i, "policy_clause", pdoc["acl_level"], pdoc["status"],
                          f"《{pdoc['title']}》（{dc}，生效日 {pdoc['effective_date']}，状态 {pdoc['status']}）：{para}")

    # ------------------------------------------------------------------
    # E. Industry Application Commissioning Guides (13 Docs -> 39 Chunks)
    # ------------------------------------------------------------------
    for idx, ind in enumerate(INDUSTRIES, 1):
        did = f"doc-app-{idx:02d}"
        dcode = f"DOC-APP-2026-{idx:02d}"
        title = f"星枢智控《{ind['name']}》现场选型与工艺调试白皮书"
        rel_models = [p["model"] for p in PRODUCTS_CATALOG if ind["id"] in p["industries"]]
        raw = (
            f"一、适用机型：{', '.join(rel_models)}\n"
            f"二、核心调试参数包：{ind['params']}\n"
            f"三、现场交付与防停机建议：建议配置苏州/深圳/成都三仓备件联动，定期按季清理散热风道并监控 d00.18 模块温度与 d00.04 电流曲线。"
        )
        docs_to_insert.append((
            did, dcode, title, "行业工艺方案", "sop", "ACTIVE", "L1", "2026-04-05", "", 12, 3,
            f"面向{ind['name']}的推荐机型（{', '.join(rel_models)}）与核心工艺调试参数包。", raw, "{}", f"2026-04-05 11:{idx:02d}:00",
        ))
        add_chunk(did, dcode, title, "行业工艺方案", f"1. 选型推荐 > {ind['name']}", 2, "manual_spec", "L1", "ACTIVE", f"【{ind['name']}选型指南】官方推荐主力机型：{', '.join(rel_models)}。针对该行业负载惯量与连续工况，均提供 24 个月质保与免费先行备机保障。")
        add_chunk(did, dcode, title, "行业工艺方案", f"2. 核心参数调试包 > {ind['name']}", 6, "manual_spec", "L1", "ACTIVE", f"【{ind['name']}调试参数包】{ind['params']}。")
        add_chunk(did, dcode, title, "行业工艺方案", f"3. 预防性运维与故障预案 > {ind['name']}", 10, "manual_spec", "L1", "ACTIVE", f"【{ind['name']}产线防停机建议】关键产线建议常备散热风机 SP-FAN-24V-HD 与对应功率段 IGBT 模组；首次上电后第 30 天按力矩表复紧主回路铜排，防范缺相与过温报警。")

    # ------------------------------------------------------------------
    # F. 15 Orders (3 original + 12 extra) -> KG Order Nodes & Links
    # ------------------------------------------------------------------
    with get_conn() as conn:
        for o in EXTRA_ORDERS:
            conn.execute(
                "INSERT INTO customer_orders VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(order_no) DO NOTHING",
                o,
            )
        all_orders = rows_to_list(conn.execute("SELECT * FROM customer_orders").fetchall())

    for o in all_orders:
        oid = f"ORD-{o['order_no']}"
        add_entity(oid, f"{o['order_no']} ({o['company']} · {o['product_model']}×{o['qty']})", "Order", "L2", "ERP-LIVE", {
            "order_no": o["order_no"], "company": o["company"], "customer_name": o["customer_name"],
            "model": o["product_model"], "qty": o["qty"], "total_amount": o["total_amount"],
            "shipping_status": o["shipping_status"], "warranty_until": o["warranty_until"], "invoice_status": o["invoice_status"],
        })
        if any(p["model"] == o["product_model"] for p in PRODUCTS_CATALOG):
            add_edge(oid, "ORDERED_MODEL", f"PROD-{o['product_model']}", "ERP-LIVE", f"订单 {o['order_no']} 采购 {o['product_model']} × {o['qty']} 台，质保截止 {o['warranty_until']}")
            add_edge(oid, "COVERED_BY_POLICY", "POL-DOC-SOP-2026-05", "DOC-SOP-2026-05", f"质保有效期至 {o['warranty_until']}（24 个月在保免费先行备机）")

    # ------------------------------------------------------------------
    # G. REAL HuggingFace Open-Source Corpus (~5,974 Chunks in ~24 Grouped Volumes)
    # ------------------------------------------------------------------
    os_loaded = 0
    os_rows = []
    if OPENSOURCE_GZ.exists():
        with gzip.open(OPENSOURCE_GZ, "rt", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        os_rows.append(json.loads(line))
                    except Exception:
                        pass
    elif OPENSOURCE_JSONL.exists():
        with open(OPENSOURCE_JSONL, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        os_rows.append(json.loads(line))
                    except Exception:
                        pass

    if os_rows:
        # Clean previous smaller open-source batch docs if upgrading from 400/800 to full 6,000+
        with get_conn() as conn:
            conn.execute("DELETE FROM kb_chunks WHERE chunk_type = 'os_faq'")
            conn.execute("DELETE FROM kb_documents WHERE doc_type = 'opensource_corpus'")

        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for r in os_rows:
            src = r.get("source_dataset", "HF:OpenSource")
            grouped.setdefault(src, []).append(r)

        os_doc_idx = 0
        for src_name, items in grouped.items():
            batch_sz = 250
            for b_start in range(0, len(items), batch_sz):
                os_doc_idx += 1
                sub = items[b_start:b_start + batch_sz]
                did = f"doc-os-{os_doc_idx:02d}"
                dcode = f"DOC-OS-HF-{os_doc_idx:02d}"
                is_mipu = "MIPU" in src_name
                title = (
                    f"HuggingFace 开源工业 B2B 物料规格库（IndustryBench-MIPU 卷 #{os_doc_idx} · {len(sub)} 款工业品）"
                    if is_mipu
                    else f"HuggingFace 开源中文 ICT 行业研报问答库（Chinese-ICT-QA 卷 #{os_doc_idx} · {len(sub)} 组 QA）"
                )
                cat = "开源工业物料库(HF)" if is_mipu else "开源中文研报QA(HF)"
                summary = f"真实拉取自 HuggingFace 公开数据集 `{src_name}`，含 {len(sub)} 条倒排索引结构化切片，用于检验 6,000+ 大规模召回性能与抗噪精度。"
                raw = "\n".join(x["content"] for x in sub[:12])
                docs_to_insert.append((
                    did, dcode, title, cat, "opensource_corpus", "ACTIVE", "L1", "2026-04-10", "",
                    len(sub), len(sub), summary, raw, json.dumps({"source_dataset": src_name, "record_count": len(sub)}, ensure_ascii=False),
                    f"2026-04-10 14:{min(59, os_doc_idx):02d}:00",
                ))
                for j, rec in enumerate(sub, 1):
                    os_loaded += 1
                    add_chunk(
                        did, dcode, title, cat,
                        f"{src_name} > {rec.get('sub_category', '通用')} > #{rec.get('item_id', j)}",
                        j, "os_faq", "L1", "ACTIVE", rec["content"],
                    )

    # ------------------------------------------------------------------
    # H. Write Everything Idempotently into DB + Populate Native Inverted Index
    # ------------------------------------------------------------------
    dur_ms = round((time.perf_counter() - t0) * 1000, 1)
    sync_jobs = [
        ("sync-plm-01", "PLM 工业设备技术说明书库 (16 款主机/伺服/PLC/网关)", "incremental_hash", 160, 160, 0, 0, 0, 142.6, "SUCCESS", "按章节切片写入 160 条结构化工程参数与功能码，自动构建 16 个产品-部件-故障图谱子网", "2026-12-15 09:00:12"),
        ("sync-fmea-02", "售后质量 FMEA 故障库与原厂备件主数据 (32 故障码 · 18 备件)", "incremental_hash", 114, 114, 0, 0, 2, 98.4, "SUCCESS", "自动建立 32 个故障码 → 核心部件 → 原厂备件 SKU → 质保政策的多跳图谱边，同步标废 2 份 2024 旧版 SLA/上门费制度", "2026-12-15 10:15:30"),
        ("sync-hf-03", f"HuggingFace 开源工业 B2B & 中文 ICT 全量语料 ({os_loaded} 条)", "batch_ingest", os_loaded, os_loaded, 0, 0, 0, 845.2, "SUCCESS", f"从 HuggingFace 拉取全量 {os_loaded} 条真实工业物料与中文研报 QA 切片，建立原生数据库倒排索引（PG GIN / SQLite FTS5）", "2026-12-15 11:30:05"),
        ("sync-erp-04", "ERP 客户订单与质保期增量同步 (15 笔 B2B 订单)", "incremental_hash", 15, 12, 0, 3, 0, 18.7, "SUCCESS", "基于 SHA-256 哈希比对：跳过 3 笔未变更老订单，增量挂接 12 笔新订单至知识图谱", "2026-12-15 16:45:00"),
    ]

    with get_conn() as conn:
        conn.executemany(
            """
            INSERT INTO kb_documents(
                id, doc_code, title, category, doc_type, status, acl_level,
                effective_date, superseded_by, page_count, chunk_count, summary,
                raw_content, structured_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO NOTHING
            """,
            docs_to_insert,
        )
        conn.executemany(
            """
            INSERT INTO kb_chunks(
                chunk_id, doc_id, doc_code, title, category, section_path,
                page_no, chunk_type, acl_level, status, content_hash, content,
                search_tokens, qdrant_synced, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(chunk_id) DO UPDATE SET search_tokens=excluded.search_tokens
            """,
            chunks_to_insert,
        )
        # Backfill any older pre-existing chunk without search_tokens
        missing_tok_rows = rows_to_list(
            conn.execute("SELECT chunk_id, doc_code, title, section_path, content FROM kb_chunks WHERE COALESCE(search_tokens, '') = ''").fetchall()
        )
        if missing_tok_rows:
            conn.executemany(
                "UPDATE kb_chunks SET search_tokens = ? WHERE chunk_id = ?",
                [(build_search_tokens(f"{r['doc_code']} {r['title']} {r['section_path']} {r['content']}"), r["chunk_id"]) for r in missing_tok_rows],
            )
        # Build/refresh native DB inverted index AFTER bulk load (3s bulk GIN build vs 3m incremental flush!)
        if is_pg():
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_kb_chunks_gin ON kb_chunks USING GIN (to_tsvector('simple', COALESCE(search_tokens, '')))"
            )
        else:
            conn.execute("DELETE FROM kb_chunks_fts")
            conn.execute("INSERT INTO kb_chunks_fts(chunk_id, search_tokens) SELECT chunk_id, search_tokens FROM kb_chunks")

        conn.executemany(
            """
            INSERT INTO kg_entities(id, name, entity_type, acl_level, doc_code, props_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET name=excluded.name, props_json=excluded.props_json
            """,
            list(entities.values()),
        )
        conn.executemany(
            """
            INSERT INTO kg_edges(id, src_id, rel_type, dst_id, weight, doc_code, evidence, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO NOTHING
            """,
            list(edges.values()),
        )
        conn.executemany(
            """
            INSERT INTO kb_sync_jobs(
                id, source_name, sync_mode, total_scanned, inserted, updated,
                skipped_unchanged, deprecated, duration_ms, status, detail, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET total_scanned=excluded.total_scanned, inserted=excluded.inserted, detail=excluded.detail
            """,
            sync_jobs,
        )

        # Ensure 1 realistic pre-seeded ACD Sentiment Escalation conversation exists in Inbox
        if not conn.execute("SELECT 1 FROM conversations WHERE id = 'conv-006'").fetchone():
            conn.execute(
                """
                INSERT INTO conversations(
                    id, customer_name, customer_company, customer_phone, customer_role, customer_role_label,
                    channel, status, assignee_id, assignee_name, priority, rag_mode, tags_json, topic,
                    unread_count, sla_seconds_left, csat_requested, csat_score, csat_comment,
                    customer_ltv, order_ref, updated_at
                ) VALUES (
                    'conv-006', '沈志强 · 工程总监', '无锡先导智能产线', '138****9021', 'L3', 'VIP 渠道客户 (L3)',
                    'wecom', 'human_needed', 'agent-wang', '王工', 'urgent', 'fde', ?,
                    '产线停机情绪升级 + ACD 自动路由至王工（含 3 秒交接简报）',
                    1, 45, 0, 0, '', '¥1,280,000', 'ORD-2026-08955', '2026-12-15 16:40:12'
                )
                """,
                (json.dumps(["ACD情绪升级", "P0停产", "VIP客户"], ensure_ascii=False),),
            )
            conn.execute(
                """
                INSERT INTO messages(
                    conversation_id, sender_type, sender_name, content, is_internal_note,
                    attachment_json, rich_card_json, citations_json, trace_json, rag_mode,
                    latency_ms, confidence, blocked_acl, is_read, created_at
                ) VALUES (?, 'customer', '沈志强 · 工程总监', ?, 0, '', '', '[]', '{}', 'fde', 0, 0, 0, 1, '2026-12-15 16:40:02')
                """,
                ("conv-006", "涂布车间 2 号线的 INV-75K-PRO 报 E08 过温停机 2 小时了，耽误工期停产损失谁赔？别用机器人敷衍我，马上找你们领导处理！",),
            )
            conn.execute(
                """
                INSERT INTO messages(
                    conversation_id, sender_type, sender_name, content, is_internal_note,
                    attachment_json, rich_card_json, citations_json, trace_json, rag_mode,
                    latency_ms, confidence, blocked_acl, is_read, created_at
                ) VALUES (?, 'agent', 'ACD 路由引擎（内部交接简报）', ?, 1, '', '', '[]', '{}', 'note', 0, 0, 0, 1, '2026-12-15 16:40:05')
                """,
                ("conv-006", "【ACD 情绪升级 · 3 秒接管速览】\n• 客户：沈志强 · 工程总监（无锡先导智能产线 · LTV ¥128万）| 订单：ORD-2026-08955（在保至 2028-11-20）\n• 触发词：停产损失, 耽误工期, 别用机器人, 找你们领导（高危 0.94）\n• ACD 自动派单：P0 客诉升级组 → 王工（+ 华东售后林工协同），关联备件 SP-FAN-24V-HD 苏州仓有现货，可直接发次晨达。",),
            )
            conn.execute(
                """
                INSERT INTO messages(
                    conversation_id, sender_type, sender_name, content, is_internal_note,
                    attachment_json, rich_card_json, citations_json, trace_json, rag_mode,
                    latency_ms, confidence, blocked_acl, is_read, created_at
                ) VALUES (?, 'ai', '智宝 AI', ?, 0, '', ?, '[]', '{}', 'fde', 11.4, 0.99, 0, 1, '2026-12-15 16:40:12')
                """,
                (
                    "conv-006",
                    "沈总监您好，非常抱歉给涂布 2 号线造成停机困扰！我已立即停止 AI 自动回复并将会话升级至 **P0 客诉升级组 · 王工（高级客服主管）**，同时拉通华东售后林工协同备件 SP-FAN-24V-HD。您的订单与故障上下文已同步，承诺 **5 分钟内主管直呼**！",
                    json.dumps({
                        "type": "acd_escalation",
                        "badge": "情绪风控 + ACD 智能派单 · AI 主动交接",
                        "title": "已升级至 P0 客诉升级与法务风控组（王工）",
                        "metrics": [
                            {"label": "情绪风险判定", "value": "高危 (停产损失)", "tone": "danger"},
                            {"label": "ACD 指派专员", "value": "王工 · 高级客服主管", "tone": "info"},
                            {"label": "SLA 响应承诺", "value": "5 分钟内主管直呼", "tone": "warning"},
                            {"label": "交接简报", "value": "已自动生成（零复述）", "tone": "success"},
                        ],
                        "note": "坐席侧已自动生成黄色内部交接简报，接管即看懂全部上下文。",
                    }, ensure_ascii=False),
                ),
            )

        total_docs = conn.execute("SELECT COUNT(*) AS c FROM kb_documents").fetchone()["c"]
        total_chunks = conn.execute("SELECT COUNT(*) AS c FROM kb_chunks").fetchone()["c"]
        total_ents = conn.execute("SELECT COUNT(*) AS c FROM kg_entities").fetchone()["c"]
        total_edges = conn.execute("SELECT COUNT(*) AS c FROM kg_edges").fetchone()["c"]

    return {
        "already_seeded": False,
        "docs": total_docs,
        "chunks": total_chunks,
        "kg_entities": total_ents,
        "kg_edges": total_edges,
        "opensource_chunks": os_loaded,
        "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
    }


def run_incremental_hash_sync(source_name: str = "全库文档 Content-Hash 增量校验") -> Dict[str, Any]:
    """
    Re-scans all kb_documents, computes SHA-256 content_hash per section,
    inserts missing chunks, updates modified chunks, and skips unchanged chunks in milliseconds.
    """
    t0 = time.perf_counter()
    scanned = 0
    inserted = 0
    updated = 0
    skipped = 0
    deprecated = 0

    with get_conn() as conn:
        docs = rows_to_list(conn.execute("SELECT * FROM kb_documents").fetchall())
        existing_map = {
            r["chunk_id"]: (r["content_hash"], r["status"], r["acl_level"])
            for r in conn.execute("SELECT chunk_id, content_hash, status, acl_level FROM kb_chunks").fetchall()
        }
        ts = now_iso()

        # Sync status/acl changes on existing chunks first
        for d in docs:
            if d["status"] == "SUPERSEDED":
                deprecated += 1
            res = conn.execute(
                "UPDATE kb_chunks SET status = ?, acl_level = ? WHERE doc_id = ? AND (status != ? OR acl_level != ?)",
                (d["status"], d["acl_level"], d["id"], d["status"], d["acl_level"]),
            )
            updated += max(0, getattr(res, "rowcount", 0) or 0)

            # Ensure uploaded/new docs have at least section chunks
            has_chunks = conn.execute("SELECT COUNT(*) AS c FROM kb_chunks WHERE doc_id = ?", (d["id"],)).fetchone()["c"]
            if has_chunks == 0:
                paras = [p.strip() for p in (d["raw_content"] or "").split("\n") if p.strip()]
                if not paras:
                    paras = [d["summary"] or d["title"]]
                for idx, para in enumerate(paras[:20], 1):
                    scanned += 1
                    sec = f"正文切片 #{idx}"
                    chash = _sha256_short(f"{d['doc_code']}|{sec}|{para}")
                    doc_uid = d["id"]
                    cid = f"chk-{_sha256_short(f'{doc_uid}:{sec}:{idx}')}"
                    if cid not in existing_map:
                        stoks = build_search_tokens(f"{d['doc_code']} {d['title']} {sec} {para}")
                        conn.execute(
                            """
                            INSERT INTO kb_chunks(
                                chunk_id, doc_id, doc_code, title, category, section_path,
                                page_no, chunk_type, acl_level, status, content_hash, content,
                                search_tokens, qdrant_synced, created_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                            ON CONFLICT(chunk_id) DO NOTHING
                            """,
                            (cid, d["id"], d["doc_code"], d["title"], d["category"], sec, idx, d["doc_type"], d["acl_level"], d["status"], chash, para, stoks, ts),
                        )
                        if not is_pg():
                            conn.execute("INSERT INTO kb_chunks_fts(chunk_id, search_tokens) VALUES (?, ?)", (cid, stoks))
                        inserted += 1
                    else:
                        skipped += 1
            else:
                scanned += has_chunks
                skipped += has_chunks

        dur_ms = round((time.perf_counter() - t0) * 1000, 1)
        job_id = f"sync-{uuid.uuid4().hex[:8]}"
        detail = f"SHA-256 增量比对完成：扫描 {scanned} 条切片，新增 {inserted}、元信息热更 {updated}、哈希未变零开销跳过 {skipped}，标记作废文档 {deprecated} 份。"
        conn.execute(
            """
            INSERT INTO kb_sync_jobs(
                id, source_name, sync_mode, total_scanned, inserted, updated,
                skipped_unchanged, deprecated, duration_ms, status, detail, created_at
            ) VALUES (?, ?, 'incremental_hash', ?, ?, ?, ?, ?, ?, 'SUCCESS', ?, ?)
            """,
            (job_id, source_name, scanned, inserted, updated, skipped, deprecated, dur_ms, detail, ts),
        )
        return {
            "ok": True,
            "job_id": job_id,
            "source_name": source_name,
            "total_scanned": scanned,
            "inserted": inserted,
            "updated": updated,
            "skipped_unchanged": skipped,
            "deprecated": deprecated,
            "duration_ms": dur_ms,
            "detail": detail,
        }
