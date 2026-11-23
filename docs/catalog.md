# Lamborghini ECU Flashdaten Catalog

_Generated 2026-11-23 by lambotool v0.1.0._

**Sources:**

- `Q:\ECU FLASH\Flash Daten\2018\Flashdaten_Lamborghini_2018-05-03`
- `Q:\ECU FLASH\Flash Daten\2020\Flashdaten_Lamborghini_20201020`

## Summary

- **Base part numbers:** 48
- **SGO files scanned:** 1107 (both sets; cross-set duplicates collapsed)
- **Distinct SGO variants:** 618
- **Engine base PNs (group 909):** 2
- **Lamborghini-specific base PNs (470/4ML):** 25
- **Non-standard SGO containers:** 4
- **Invalid / non-SGO files:** 2
- **FRF containers (newer format, not decoded in Phase 1):** 544 — 53 Lamborghini, 491 other VAG/VW, 0 unparsed

## Engine ECUs (group 909)

### 470909049 — Lamborghini Aventador (LB834)

- **Module class:** Engine control unit (ECU)
- **Vendor class:** Lamborghini
- **Functional group:** 909 (Lamborghini files the engine ECU under 909; VAG standard is 906)
- **MCU:** Freescale/NXP MPC5500-family PowerPC (e200z6 core; MPC5554 / MPC5567 class (2 MiB flash))
- **Flash geometry:** 2 MiB device: code @0x40000 (~896 KB) + calibration @0x1c0000 (256 KB); boot/shadow below 0x40000 is the bootloader and is not present in the flashdaten (not reflashed).
- **Device size:** 2 MiB (0x200000)
- **Variants:** 402
- **Revision suffixes:** 76 distinct ('' … 'T')
- **Versions:** 399 distinct (1012 … Z122)

| block | address | size | role |
|------:|:--------|:-----|:-----|
| 0 | 0x040000 | 1 MiB | code |
| 1 | 0x1C0000 | 256 KiB | calibration |

- **CPU evidence:** MPC5500 peripheral register footprint across the image — FlexCAN (0xFFFC), INTC (0xFFF4), SIU (0xC3F9), eMIOS (0xC3FA), DSPI (0xFFF9), eSCI (0xFFFB), XBAR/ECSM (0xFFF0) — far above the random baseline. No supplier/toolchain ASCII in the image: identified by register map, not strings. MPC5554-vs-5567 needs the PCB marking.

**Build labels (340):**

- `L0B51C0A_50`
- `L0B51C0A_MY14RC_EU5_201`
- `L0B51C0A_MY14RC_EU_201`
- `L0B51C0A_MY14RC_JAP_201`
- `L0B51C0A_MY14RC_TAIW_201`
- `L0B51C0A_MY14RC_USA_201`
- `L0B51C1A_MY14RC_50T`
- `L0B51C1A_MY14RC_SOUND_EU5_203`
- `L0B51C1A_MY14RC_SOUND_EU_203`
- `L0B51C1A_MY14RC_SOUND_JAP_203`
- `L0B51C1A_MY14RC_SOUND_TAIW_203`
- `L0B51C1A_MY14RC_SOUND_USA_203`
- `L0B52C02_MY15RC_EU5_123`
- `L0B52C02_V`
- `L0B71B00_MY15RC_50`
- `L0B71B00_MY15RC_EU5_PC76_293`
- `L0B71B00_MY15RC_EU_PC76_293`
- `L0B71B00_MY15RC_JAP_PC76_293`
- `L0B71B00_MY15RC_SOUND_EU5_PC76_296`
- `L0B71B00_MY15RC_SOUND_EU_PC76_296`
- `L0B71B00_MY15RC_SOUND_JAP_PC76_296`
- `L0B71B00_MY15RC_SOUND_TAIW_PC76_296`
- `L0B71B00_MY15RC_SOUND_USA_PC76_296`
- `L0B71B00_MY15RC_TAIW_PC76_293`
- `L0B71B00_MY15RC_USA_PC76_293`
- `L0B71B00_MY15SV_EU5_PC32_293`
- `L0B71B00_MY15SV_EU_PC32_293`
- `L0B71B00_MY15SV_JAP_PC32_293`
- `L0B71B00_MY15SV_SOUND_EU5_PC32_296`
- `L0B71B00_MY15SV_SOUND_EU_PC32_296`
- `L0B71B00_MY15SV_SOUND_JAP_PC32_296`
- `L0B71B00_MY15SV_SOUND_TAIW_PC32_296`
- `L0B71B00_MY15SV_SOUND_USA_PC32_296`
- `L0B71B00_MY15SV_TAIW_PC32_293`
- `L0B71B00_MY15SV_USA_PC32_293`
- `L0C70601_MY16SV_EU5_PC32_301`
- `L0C70601_MY16SV_EU_PC32_301`
- `L0C70601_MY16SV_JAP_PC32_301`
- `L0C70601_MY16SV_TAIW_PC32_301`
- `L0C70601_MY16SV_USA_PC32_301`
- `L0C70601_MY16_EU5_PC76_300`
- `L0C70601_MY16_EU_PC76_300`
- `L0C70601_MY16_JAP_PC76_300`
- `L0C70601_MY16_TAIW_PC76_300`
- `L0C70601_MY16_USA_PC76_300`
- `L0C70606_MY15RC_50T`
- `L0C70606_MY16SV_EU5_PC32_303`
- `L0C70606_MY16SV_EU_PC32_303`
- `L0C70606_MY16SV_JAP_PC32_303`
- `L0C70606_MY16SV_SOUND_EU5_PC32_304`
- `L0C70606_MY16SV_SOUND_EU_PC32_304`
- `L0C70606_MY16SV_SOUND_JAP_PC32_304`
- `L0C70606_MY16SV_SOUND_TAIW_PC32_304`
- `L0C70606_MY16SV_SOUND_USA_PC32_304`
- `L0C70606_MY16SV_TAIW_PC32_303`
- `L0C70606_MY16SV_USA_PC32_303`
- `L0C70606_MY16_EU5_PC76_303`
- `L0C70606_MY16_EU_PC76_303`
- `L0C70606_MY16_JAP_PC76_303`
- `L0C70606_MY16_SOUND_EU5_PC76_304`
- `L0C70606_MY16_SOUND_EU_PC76_304`
- `L0C70606_MY16_SOUND_JAP_PC76_304`
- `L0C70606_MY16_SOUND_TAIW_PC76_304`
- `L0C70606_MY16_SOUND_USA_PC76_304`
- `L0C70606_MY16_TAIW_PC76_303`
- `L0C70606_MY16_USA_PC76_303`
- `L0C80800_MY13_EU5_PC76_N`
- `L0C80800_MY13_EU5_SOUND_PC76_N`
- `L0C80800_MY13_EU_PC76_N`
- `L0C80800_MY13_EU_SOUND_PC76_N`
- `L0C80800_MY13_JAP_PC76_N`
- `L0C80800_MY13_JAP_SOUND_PC76_N`
- `L0C80800_MY13_TAIW_PC76_N`
- `L0C80800_MY13_TAIW_SOUND_PC76_N`
- `L0C80800_MY13_USA_PC76_N`
- `L0C80800_MY13_USA_SOUND_PC76_N`
- `L0C80800_MY1450T`
- `L0C80800_MY16SV_EU5_PC32_N`
- `L0C80800_MY16SV_EU5_SOUND_PC32_N`
- `L0C80800_MY16SV_EU_PC32_N`
- `L0C80800_MY16SV_EU_SOUND_PC32_N`
- `L0C80800_MY16SV_JAP_PC32_N`
- `L0C80800_MY16SV_JAP_SOUND_PC32_N`
- `L0C80800_MY16SV_TAIW_PC32_N`
- `L0C80800_MY16SV_TAIW_SOUND_PC32_N`
- `L0C80800_MY16SV_USA_PC32_N`
- `L0C80800_MY16SV_USA_SOUND_PC32_N`
- `L0C80800_MY16_EU5_PC76_N`
- `L0C80800_MY16_EU5_SOUND_PC76_N`
- `L0C80800_MY16_EU_PC76_N`
- `L0C80800_MY16_EU_SOUND_PC76_N`
- `L0C80800_MY16_JAP_PC76_N`
- `L0C80800_MY16_JAP_SOUND_PC76_N`
- `L0C80800_MY16_TAIW_PC76_N`
- `L0C80800_MY16_TAIW_SOUND_PC76_N`
- `L0C80800_MY16_USA_PC76_N`
- `L0C80800_MY16_USA_SOUND_PC76_N`
- `L0C80U00_MY17SV_EU5_PC32_NSL_CDS1200_440`
- `L0C80U00_MY17SV_EU_PC32_NSL_CDS1500_440`
- `L0C80U00_MY17SV_JAP_PC32_NSL_CDS1200_440`
- `L0C80U00_MY17SV_TAIW_PC32_NSL_CDS1500_440`
- `L0C80U00_MY17SV_USA_PC32_NSL_CDS1500_440`
- `L0C80U00_MY17_EU5_PC76_NSL_CDS1200_440`
- `L0C80U00_MY17_EU_PC76_NSL_CDS1200_440`
- `L0C80U00_MY17_JAP_PC76_NSL_CDS1200_440`
- `L0C80U00_MY17_TAIW_PC76_NSL_CDS1200_440`
- `L0C80U00_MY17_USA_PC76_NSL_CDS1200_440`
- `L0C80V00_MY17SV_EU5_PC32_NSL_CDS1500_N`
- `L0C80V00_MY17SV_EU_PC32_NSL_CDS1500_N`
- `L0C80V00_MY17SV_JAP_PC32_NSL_CDS1500_N`
- `L0C80V00_MY17SV_TAIW_PC32_NSL_CDS1500_N`
- `L0C80V00_MY17SV_USA_PC32_NSL_CDS1500_N`
- `L0C80V00_MY17_EU5_PC76_NSL_CDS1200_N`
- `L0C80V00_MY17_EU_PC76_NSL_CDS1200_N`
- `L0C80V00_MY17_JAP_PC76_NSL_CDS1200_N`
- `L0C80V00_MY17_TAIW_PC76_NSL_CDS1200_N`
- `L0C80V00_MY17_USA_PC76_NSL_CDS1200_N`
- `L0C80X00_MY13_EU5_PC76_3304`
- `L0C80X00_MY13_EU5_PC76_SOUND_3314`
- `L0C80X00_MY13_EU_PC76_3300`
- `L0C80X00_MY13_EU_PC76_SOUND_3310`
- `L0C80X00_MY13_JAP_PC76_3303`
- `L0C80X00_MY13_JAP_PC76_SOUND_3313`
- `L0C80X00_MY13_TAIW_PC76_3301`
- `L0C80X00_MY13_TAIW_PC76_SOUND_3311`
- `L0C80X00_MY13_USA_PC76_3302`
- `L0C80X00_MY13_USA_PC76_SOUND_3312`
- `L0C80X00_MY1450T`
- `L0C80X00_MY16SV_EU5_PC32_3609`
- `L0C80X00_MY16SV_EU5_PC32_SOUND_3619`
- `L0C80X00_MY16SV_EU_PC32_3605`
- `L0C80X00_MY16SV_EU_PC32_SOUND_3615`
- `L0C80X00_MY16SV_JAP_PC32_3608`
- `L0C80X00_MY16SV_JAP_PC32_SOUND_3618`
- `L0C80X00_MY16SV_TAIW_PC32_3606`
- `L0C80X00_MY16SV_TAIW_PC32_SOUND_3616`
- `L0C80X00_MY16SV_USA_PC32_3607`
- `L0C80X00_MY16SV_USA_PC32_SOUND_3617`
- `L0C80X00_MY16_EU5_PC76_3604`
- `L0C80X00_MY16_EU5_PC76_SOUND_3614`
- `L0C80X00_MY16_EU_PC76_3600`
- `L0C80X00_MY16_EU_PC76_SOUND_3610`
- `L0C80X00_MY16_JAP_PC76_3603`
- `L0C80X00_MY16_JAP_PC76_SOUND_3613`
- `L0C80X00_MY16_TAIW_PC76_3601`
- `L0C80X00_MY16_TAIW_PC76_SOUND_3611`
- `L0C80X00_MY16_USA_PC76_3602`
- `L0C80X00_MY16_USA_PC76_SOUND_3612`
- `L0C80X00_MY17SV_EU5_PC32_3709`
- `L0C80X00_MY17SV_EU_PC32_3705`
- `L0C80X00_MY17SV_EU_PC32_SOUND_3715`
- `L0C80X00_MY17SV_JAP_PC32_3708`
- `L0C80X00_MY17SV_TAIW_PC32_3706`
- `L0C80X00_MY17SV_TAIW_PC32_SOUND_3716`
- `L0C80X00_MY17SV_USA_PC32_3707`
- `L0C80X00_MY17SV_USA_PC32_SOUND_3717`
- `L0C80X00_MY17_EU5_PC76_3704`
- `L0C80X00_MY17_EU_PC76_3700`
- `L0C80X00_MY17_EU_PC76_SOUND_3710`
- `L0C80X00_MY17_JAP_PC76_3703`
- `L0C80X00_MY17_TAIW_PC76_3701`
- `L0C80X00_MY17_TAIW_PC76_SOUND_3711`
- `L0C80X00_MY17_USA_PC76_3702`
- `L0C80X00_MY17_USA_PC76_SOUND_3712`
- `L0C81200_MY13V`
- `L0C81200_MY13_EU5_PC76_3324`
- `L0C81200_MY13_EU5_PC76_3334_SOUND`
- `L0C81200_MY13_EU_PC76_3320`
- `L0C81200_MY13_EU_PC76_3330_SOUND`
- `L0C81200_MY13_JAP_PC76_3323`
- `L0C81200_MY13_JAP_PC76_3333_SOUND`
- `L0C81200_MY13_TAIW_PC76_3321`
- `L0C81200_MY13_TAIW_PC76_3331_SOUND`
- `L0C81200_MY13_USA_PC76_3322`
- `L0C81200_MY13_USA_PC76_3332_SOUND`
- `L0C81200_MY1450T`
- `L0C81200_MY16SV_EU5_PC32_3629`
- `L0C81200_MY16SV_EU5_PC32_3639_SOUND`
- `L0C81200_MY16SV_EU_PC32_3625`
- `L0C81200_MY16SV_EU_PC32_3635_SOUND`
- `L0C81200_MY16SV_JAP_PC32_3628`
- `L0C81200_MY16SV_JAP_PC32_3638_SOUND`
- `L0C81200_MY16SV_TAIW_PC32_3626`
- `L0C81200_MY16SV_TAIW_PC32_3636_SOUND`
- `L0C81200_MY16SV_USA_PC32_3627`
- `L0C81200_MY16SV_USA_PC32_3637_SOUND`
- `L0C81200_MY16_EU5_PC76_3624`
- `L0C81200_MY16_EU5_PC76_3634_SOUND`
- `L0C81200_MY16_EU_PC76_3620`
- `L0C81200_MY16_EU_PC76_3630_SOUND`
- `L0C81200_MY16_JAP_PC76_3623`
- `L0C81200_MY16_JAP_PC76_3633_SOUND`
- `L0C81200_MY16_TAIW_PC76_3621`
- `L0C81200_MY16_TAIW_PC76_3631_SOUND`
- `L0C81200_MY16_USA_PC76_3622`
- `L0C81200_MY16_USA_PC76_3632_SOUND`
- `L0C81200_MY17SV_EU5_PC32_3729`
- `L0C81200_MY17SV_EU5_PC32_3739_SOUND`
- `L0C81200_MY17SV_EU_PC32_3725`
- `L0C81200_MY17SV_EU_PC32_3735_SOUND`
- `L0C81200_MY17SV_JAP_PC32_3728`
- `L0C81200_MY17SV_JAP_PC32_3738_SOUND`
- `L0C81200_MY17SV_TAIW_PC32_3726`
- `L0C81200_MY17SV_TAIW_PC32_3736_SOUND`
- `L0C81200_MY17SV_USA_PC32_3727`
- `L0C81200_MY17SV_USA_PC32_3737`
- `L0C81200_MY17_EU5_PC76_3724`
- `L0C81200_MY17_EU5_PC76_3734_SOUND`
- `L0C81200_MY17_EU_PC76_3720`
- `L0C81200_MY17_EU_PC76_3730_SOUND`
- `L0C81200_MY17_JAP_PC76_3723`
- `L0C81200_MY17_JAP_PC76_3733_SOUND`
- `L0C81200_MY17_TAIW_PC76_3721`
- `L0C81200_MY17_TAIW_PC76_3731_SOUND`
- `L0C81200_MY17_USA_PC76_3722`
- `L0C81200_MY17_USA_PC76_3732_SOUND`
- `L0CA0Z02_MY17FLC`
- `L0CA0Z02_MY17FL_PC19_EU5_PB_1002`
- `L0CA0Z02_MY17FL_PC19_EU_PB_1002`
- `L0CA0Z02_MY17FL_PC19_JAP_PB_1002`
- `L0CA0Z02_MY17FL_PC19_KOR_PB_1002`
- `L0CA0Z02_MY17FL_PC19_TAIW_PB_1002`
- `L0CA0Z02_MY17FL_PC19_USA_PB_1002`
- `L0CA1600_MY18_PC19_EU5_1048`
- `L0CA1600_MY18_PC19_EU_1048`
- `L0CA1600_MY18_PC19_JAP_1048`
- `L0CA1600_MY18_PC19_KOR_1048`
- `L0CA1600_MY18_PC19_TAIW_1048`
- `L0CA1600_MY18_PC19_USA_1048`
- `L0CA1704_MY18_PC19_EU5_1056`
- `L0CA1704_MY18_PC19_EU5_1057`
- `L0CA1704_MY18_PC19_EU_1056`
- `L0CA1704_MY18_PC19_JAP_1056`
- `L0CA1704_MY18_PC19_KOR_1056`
- `L0CA1704_MY18_PC19_TAIW_1056`
- `L0CA1704_MY18_PC19_USA_1056`
- `L0CB0C04_MY19C`
- `L0CB0C04_MY19S_PC19_EU5_295`
- `L0CB0C04_MY19S_PC19_EU5_296`
- `L0CB0C04_MY19S_PC19_EU_295`
- `L0CB0C04_MY19S_PC19_EU_296`
- `L0CB0C04_MY19S_PC19_JAP_295`
- `L0CB0C04_MY19S_PC19_KOREA_295`
- `L0CB0C04_MY19S_PC19_KOREA_296`
- `L0CB0C04_MY19S_PC19_TAIW_295`
- `L0CB0C04_MY19S_PC19_TAIW_296`
- `L0CB0C04_MY19S_PC19_USA_295`
- `L0DI5S02_X011_T`
- `L0DI5S02_Y011_T`
- `L0DI6000_U001_T`
- `L0DI6A00_U004`
- `L0DI6A00_U005`
- `L0DI6A00_V004`
- `L0DI6A00_V005`
- `L0DI6L00_U007`
- `L0DI6L00_V007`
- `L0DI6L00_Z007`
- `L0DI6P06_U008_05`
- `L0DI6P06_V008_05`
- `L0DI6P06_Z008_05`
- `L0DI6R08_U121_05`
- `L0DI6R08_V121_05`
- `L0DI6R08_W121_05`
- `L0DI6R08_Y121_05`
- `L0DI6R08_Z121_05`
- `L0DI6R08_Z121_S`
- `L0DI6R12_2012`
- `L0DI6R12_U122`
- `L0DI6R12_V122`
- `L0DI6R12_W122`
- `L0DI6R12_Y122`
- `L0DI6R12_Z122`
- `L0DI6U00_EU5_1204`
- `L0DI6U00_EU_1200`
- `L0DI6U00_JAP_1203`
- `L0DI6U00_SOUND_1205`
- `L0DI6U00_TAIW_1201`
- `L0DI6U00_USA_1202`
- `L0LS2802_U014_76`
- `L0LS2802_U014_S`
- `L0LS2802_V014_76`
- `L0LS2802_V014_S`
- `L0LS2802_W014_76`
- `L0LS2802_W014_S`
- `L0LS2802_Y014_76`
- `L0LS2802_Y014_S`
- `L0LS2802_Z014_76`
- `L0LS2802_Z014_S`
- `L0LS2B06_1401_18`
- `L0LS2B06_1402_78`
- `L0LS2B06_1403_78`
- `L0LS2B06_1404_78`
- `L0LS2B06_1405_78`
- `L0LS2B06_1406_78`
- `L0LS2B06_1407_18_E`
- `L0LS2B06_1408_18_E`
- `L0LS2B06_1409_18_E`
- `L0LS2B06_1410_18_E`
- `L0LS2B06_EU5MY13_9013`
- `L0LS2B06_EU5MY14_50`
- `L0LS2B06_EUMY13_6013`
- `L0LS2B06_EUMY14_50`
- `L0LS2B06_JAPMY13_8013`
- `L0LS2B06_JAPMY14_50`
- `L0LS2B06_TAIWMY13_7013`
- `L0LS2B06_TAIWMY14_50`
- `L0LS2B06_USAMY13_1113`
- `L0LS2B06_USAMY14_1214`
- `L0LS2B06_USAMY14_50`
- `L0UB0300_MY18SV2_PC18_EU_488`
- `L0UB0400_MY18SV2_PC18_EU5_490`
- `L0UB0400_MY18SV2_PC18_EU_490`
- `L0UB0400_MY18SV2_PC18_JAP_490`
- `L0UB0400_MY18SV2_PC18_KOR_490`
- `L0UB0400_MY18SV2_PC18_KOR_492`
- `L0UB0400_MY18SV2_PC18_USA_490`
- `L0UB0500_MY20SVJ_PC18_EU_023`
- `L0UB0500_MY20SVJ_PC18_JAP_023`
- `L0UB0500_MY20SVJ_PC18_USA_023`
- `L0UB0500_MY20S_PC19_EU_026`
- `L0UB0500_MY20S_PC19_JAP_026`
- `L0UB0500_MY20S_PC19_USA_026`
- `L0UB0700_MY20SVJ_PC18_EU_028`
- `L0UB0700_MY20SVJ_PC18_JAP_028`
- `L0UB0700_MY20SVJ_PC18_USA_028`
- `L0UB0700_MY20S_PC19_EU_029`
- `L0UB0700_MY20S_PC19_EU_031`
- `L0UB0700_MY20S_PC19_JAP_029`
- `L0UB0700_MY20S_PC19_JAP_031`
- `L0UB0700_MY20S_PC19_USA_029`
- `L0UB0700_MY20S_PC19_USA_031`
- `L0UB0800_MY21S_PC19_USA_32`
- `L0UC0100_MY21SVJ_PC18_KOR_45`
- `L0UC0100_MY21S_PC19_KOR_44`
- `L0UI0100_MY12_EU5_PC76_1224`
- `L0UI0100_MY12_EU_PC76_1220`
- `L0UI0100_MY12_JAP_PC76_1223`
- `L0UI0100_MY12_TAIW_PC76_1221`
- `L0UI0100_MY12_USA_PC76_1222`
- `L0UI0100_MY12_USA_PC76_1232_SOUND`

### 470909554 — Lamborghini Aventador (LB834)

- **Module class:** Engine control unit (ECU)
- **Vendor class:** Lamborghini
- **Functional group:** 909 (Lamborghini files the engine ECU under 909; VAG standard is 906)
- **Status:** shipped only as FRF (newer container); catalogued by part number, not decoded in Phase 1
- **Variants:** 0
- **FRF containers (newer format, not decoded):** 6

## Other control units

| Base PN | Platform | Module class | Vendor | Variants | FRF | Versions |
|:--------|:---------|:-------------|:-------|---------:|----:|:---------|
| `470501397` | Lamborghini Aventador (LB834) | Control unit (VAG group 501) | Lamborghini | 0 | 3 |  |
| `470614517` | Lamborghini Aventador (LB834) | ABS / ESP brake control unit | Lamborghini | 6 |  | 6 |
| `4ML713120` | Lamborghini Urus | Control unit (VAG group 713) | Lamborghini | 0 | 6 |  |
| `470820043` | Lamborghini Aventador (LB834) | HVAC / climate control unit | Lamborghini | 4 |  | 0100, 0110, 0120, X167 |
| `470907144` | Lamborghini Aventador (LB834) | Electronic control unit (generic) | Lamborghini | 2 |  | 0600, 0610 |
| `470907273` | Lamborghini Aventador (LB834) | Electronic control unit (generic) | Lamborghini | 3 |  | 0321, 0329, 0501 |
| `470907376` | Lamborghini Aventador (LB834) | Electronic control unit (generic) | Lamborghini | 6 |  | 6 |
| `470907441` | Lamborghini Aventador (LB834) | Electronic control unit (generic) | Lamborghini | 2 |  | 0020, 0040 |
| `470907468` | Lamborghini Aventador (LB834) | Electronic control unit (generic) | Lamborghini | 2 |  | 0091, 0100 |
| `4ML907159` | Lamborghini Urus | Electronic control unit (generic) | Lamborghini | 0 | 3 |  |
| `4ML907561` | Lamborghini Urus | Electronic control unit (generic) | Lamborghini | 0 | 5 |  |
| `4ML907589` | Lamborghini Urus | Electronic control unit (generic) | Lamborghini | 0 | 14 |  |
| `470919475` | Lamborghini Aventador (LB834) | Instrument / information display unit | Lamborghini | 3 |  | 0011, 0012, 0016 |
| `4ML919617` | Lamborghini Urus | Instrument / information display unit | Lamborghini | 0 | 3 |  |
| `470920034` | Lamborghini Aventador (LB834) | Instrument cluster | Lamborghini | 1 |  | 9012 |
| `470920900` | Lamborghini Aventador (LB834) | Instrument cluster | Lamborghini | 31 |  | 26 |
| `470927156` | Lamborghini Aventador (LB834) | Transmission control unit (TCU) | Lamborghini | 11 |  | 11 |
| `470927256` | Lamborghini Aventador (LB834) | Transmission control unit (TCU) | Lamborghini | 20 |  | 20 |
| `4ML927158` | Lamborghini Urus | Transmission control unit (TCU) | Lamborghini | 0 | 11 |  |
| `470959433` | Lamborghini Aventador (LB834) | Comfort control unit (door / seat / airbag) | Lamborghini | 16 |  | 16 |
| `470959655` | Lamborghini Aventador (LB834) | Comfort control unit (door / seat / airbag) | Lamborghini | 0 | 2 |  |
| `470959792` | Lamborghini Aventador (LB834) | Comfort control unit (door / seat / airbag) | Lamborghini | 2 |  | 0701, 0702 |
| `470959793` | Lamborghini Aventador (LB834) | Comfort control unit (door / seat / airbag) | Lamborghini | 2 |  | 0701, 0702 |
| `4T0820043` | Shared VAG (Audi C7-era A6/A7 class) | HVAC / climate control unit | Shared-Audi/VAG | 6 |  | 6 |
| `01S907554` | Shared VAG (01S transmission assembly) | Electronic control unit (generic) | Shared-Audi/VAG | 5 |  | 5 |
| `4H0907063` | Shared VAG (Audi D4 A8 class) | Electronic control unit (generic) | Shared-Audi/VAG | 6 |  | 6 |
| `4H0907064` | Shared VAG (Audi D4 A8 class) | Electronic control unit (generic) | Shared-Audi/VAG | 11 |  | 11 |
| `4H0907440` | Shared VAG (Audi D4 A8 class) | Electronic control unit (generic) | Shared-Audi/VAG | 1 |  | 0030 |
| `4T0907777` | Shared VAG (Audi C7-era A6/A7 class) | Electronic control unit (generic) | Shared-Audi/VAG | 7 |  | 7 |
| `8F0907441` | Shared VAG (Audi 8F A5 Cabriolet class) | Electronic control unit (generic) | Shared-Audi/VAG | 2 |  | 0040, X011 |
| `8K0907063` | Shared VAG (Audi B8 A4 class) | Electronic control unit (generic) | Shared-Audi/VAG | 5 |  | 5 |
| `8K0907064` | Shared VAG (Audi B8 A4 class) | Electronic control unit (generic) | Shared-Audi/VAG | 12 |  | 12 |
| `8K0907144` | Shared VAG (Audi B8 A4 class) | Electronic control unit (generic) | Shared-Audi/VAG | 4 |  | 0710, 0730, 0740, 0750 |
| `8K0907440` | Shared VAG (Audi B8 A4 class) | Electronic control unit (generic) | Shared-Audi/VAG | 1 |  | 0020 |
| `8K0907801` | Shared VAG (Audi B8 A4 class) | Electronic control unit (generic) | Shared-Audi/VAG | 1 |  | C002 |
| `8R0907468` | Shared VAG (Audi 8R Q5 class) | Electronic control unit (generic) | Shared-Audi/VAG | 5 |  | 5 |
| `8T0907468` | Shared VAG (Audi 8T A5 class) | Electronic control unit (generic) | Shared-Audi/VAG | 1 |  | 0117 |
| `V03907064` | Shared / unattributed VAG platform | Electronic control unit (generic) | Shared-Audi/VAG | 3 |  | Z190, Z191, Z193 |
| `8K0919475` | Shared VAG (Audi B8 A4 class) | Instrument / information display unit | Shared-Audi/VAG | 1 |  | 0060 |
| `4T0920900` | Shared VAG (Audi C7-era A6/A7 class) | Instrument cluster | Shared-Audi/VAG | 23 |  | 23 |
| `4T0953513` | Shared VAG (Audi C7-era A6/A7 class) | Steering column control module | Shared-Audi/VAG | 3 |  | 0070, 0080, 0090 |
| `8K0953568` | Shared VAG (Audi B8 A4 class) | Steering column control module | Shared-Audi/VAG | 2 |  | 0004, 0005 |
| `4S0959760` | Shared VAG (Audi R8 Type 4S / Huracán class) | Comfort control unit (door / seat / airbag) | Shared-Audi/VAG | 1 |  | 0020 |
| `4T0959000` | Shared VAG (Audi C7-era A6/A7 class) | Comfort control unit (door / seat / airbag) | Shared-Audi/VAG | 1 |  | 9000 |
| `4T0959792` | Shared VAG (Audi C7-era A6/A7 class) | Comfort control unit (door / seat / airbag) | Shared-Audi/VAG | 2 |  | 9000 |
| `4T0959793` | Shared VAG (Audi C7-era A6/A7 class) | Comfort control unit (door / seat / airbag) | Shared-Audi/VAG | 2 |  | 9000 |

## Non-standard containers

Valid SGO files whose name/IDENT is not a standard VAG part number:

| File | Set | IDENT name | Version | Blocks | Device |
|:-----|:----|:-----------|:--------|-------:|:-------|
| `Dtpm6chLLB83x_0310.sgo` | 2018 | `Dtpm6chLLB83x_0310.sgm` | 0310 | 16 | 8176 KiB |
| `Dtpm6chLLB83x_0315.sgo` | 2018 | `Dtpm6chLLB83x_0315.sgm` | 0315 | 16 | 8176 KiB |
| `Dtpm6chLLB83x_0310.sgo` | 2020 | `Dtpm6chLLB83x_0310.sgm` | 0310 | 16 | 8176 KiB |
| `Dtpm6chLLB83x_0315.sgo` | 2020 | `Dtpm6chLLB83x_0315.sgm` | 0315 | 16 | 8176 KiB |

## Invalid / non-SGO files

- `dummy.sgo` (2018): not an SGML Object File
- `dummy.sgo` (2020): not an SGML Object File

## FRF containers (newer format — not decoded in Phase 1)

The 2020 set bundles 544 `*.frf` containers. These use the newer ODIS FRF format (a different container than SGO) and are catalogued by file name only; decoding them is a later phase.

- **Attributed to Lamborghini base PNs (470/4ML):** 53 (folded into the groups above)
- **Other VAG/VW modules (not Lamborghini):** 491
- **Unparsed file names:** 0

Non-Lamborghini FRF by platform prefix:

| Prefix | Count |
|:-------|------:|
| `4T0` | 141 |
| `4S0` | 68 |
| `4N0` | 50 |
| `4M1` | 40 |
| `4N2` | 33 |
| `4M0` | 28 |
| `4G0` | 15 |
| `4K0` | 15 |
| `4KE` | 13 |
| `4H0` | 12 |
| `4K1` | 11 |
| `4M6` | 9 |
| `8W0` | 9 |
| `4T7` | 8 |
| `4M8` | 7 |
| `8W1` | 6 |
| `4N6` | 5 |
| `9Y0` | 4 |
| `4MM` | 3 |
| `8WD` | 3 |
| `4K4` | 3 |
| `80A` | 3 |
| `3Q0` | 2 |
| `971` | 2 |
| `2Q0` | 1 |
