import pandas as pd
import matplotlib.pyplot as plt


# ==========================
# 文件
# ==========================

file = r"C:\Users\caozheng\Desktop\Semiconductor_Data\clean_semiconductor_revenue.xlsx"


df = pd.read_excel(
    file,
    sheet_name="All_Data"
)



companies = [
    "MU",
    "LITE",
    "INTC",
    "MRVL",
    "ARM"
]


years = [
    "2018 Y",
    "2019 Y",
    "2020 Y",
    "2021 Y",
    "2022 Y",
    "2023 Y",
    "2024 Y",
    "2025 Y",
    "2026 Y",
    "2027 Y"
]



# ==========================
# 创建画布
# ==========================

fig, axes = plt.subplots(
    3,
    2,
    figsize=(16,14)
)


axes = axes.flatten()



# ==========================
# 循环公司
# ==========================


for ax, company in zip(
    axes,
    companies
):


    temp = df[
        df["Company"] == company
    ]


    # 产品收入矩阵

    pivot = temp.pivot_table(

        index="Year",

        columns="Original_Product",

        values="Revenue",

        aggfunc="sum"

    )


    pivot = pivot.reindex(years)



    # 收入占比

    mix = (

        pivot

        /

        pivot.sum(axis=1).values.reshape(-1,1)

    ) * 100



    bottom = None



    for col in mix.columns:


        if bottom is None:


            ax.bar(

                mix.index,

                mix[col],

                label=col

            )


            bottom = mix[col].copy()


        else:


            ax.bar(

                mix.index,

                mix[col],

                bottom=bottom,

                label=col

            )


            bottom += mix[col]



    ax.set_title(
        f"{company} Revenue Mix"
    )


    ax.set_ylim(
        0,
        100
    )


    ax.set_ylabel(
        "%"
    )


    ax.tick_params(
        axis="x",
        rotation=45
    )


    ax.grid(
        axis="y",
        alpha=0.3
    )


    ax.legend(
        fontsize=8
    )



# 删除空白子图

axes[-1].axis("off")



plt.tight_layout()


plt.show()