# 2.45 GHz 微带贴片天线

本仓库保存带组员姓名的嘉立创 PCB 文件，以及 HFSS 18.2 模型、求解脚本和 S11 数据。

## 打开文件

- [手绘版专业版工程](hardware/handmade/source/Patch2450_Handmade.eprj)
- [手绘版 Gerber](hardware/handmade/gerber/Patch2450_Handmade_Gerber.zip)
- [参考版标准版工程](hardware/reference/source/Patch2450_EasyEDA_Std.json)
- [参考版 Gerber](hardware/reference/gerber/Patch2450_Gerber.zip)
- [HFSS 已求解工程包](simulation/hfss/project/Patch2450_solved.zip)
- [HFSS 独立模型](simulation/hfss/project/Patch2450.aedt)
- [HFSS 建模求解脚本](simulation/hfss/scripts/Patch2450_HFSS18.py)
- [原始 S11 数据](simulation/hfss/results/S11_dB.csv)

解压已求解工程包，保持 .aedt 与 .aedtresults 同级。在 HFSS 18.2 打开 Patch2450.aedt，进入设计 Patch2450，在 Results 下双击 S11_dB。Tools → Run Script 可以执行建模求解脚本。

![HFSS S11 曲线](simulation/hfss/results/HFSS_S11_markers.png)

## HFSS 参考版结果

2.450 GHz 处 S11 为 -17.47 dB，谷底为 2.459 GHz、-18.99 dB。连续 -10 dB 频带为 2.42101–2.49717 GHz，带宽约 76.16 MHz。模型采用 FR-4、相对介电常数 4.4、介质厚 1.60 mm、铜厚 35 μm、50 Ω 集总端口，SMA 本体和焊锡未建模。

参考版底铜与 SMA 焊区退板边 0.25 mm，中心焊区长 4.00 mm。手绘版相应改为 0.35 mm 和 3.90 mm。HFSS 数据对应参考版，手绘版独立仿真及实测待进行。
