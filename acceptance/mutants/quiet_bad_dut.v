// 负例 DUT（坏片）：片选释放后 MISO 仍随系统钟持续翻转。
// 用于验证后端安静守卫：RQUIET 必须得到 toggles>0 / pass=0，整门不得报安静。
module quiet_bad_top (
    input  wire clk,
    input  wire rst_n,
    input  wire cs_n,
    output reg  miso
);
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            miso <= 1'b0;
        else if (cs_n == 1'b1)
            miso <= ~miso; // 释放后串出仍翻（故障态）
    end
endmodule
