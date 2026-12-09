`timescale 1ns/1ps
// 负例探针：对“释放后仍翻”的坏片跑与主台同构的 20 拍安静观察，
// 输出同一套 RQUIET 机器标记（预期 pass=0），供后端守卫与验收报告核对。
module tb_quiet_bad;
    reg clk = 0;
    always #5 clk = ~clk;
    reg rst_n = 0;
    reg cs_n = 1;
    wire miso;

    quiet_bad_top dut (.clk(clk), .rst_n(rst_n), .cs_n(cs_n), .miso(miso));

    integer qidx;
    integer toggles;
    reg prev;

    initial begin
        repeat (5) @(posedge clk);
        rst_n = 1;
        repeat (2) @(posedge clk);

        toggles = 0;
        prev = miso;
        for (qidx = 0; qidx < 20; qidx = qidx + 1) begin
            @(posedge clk);
            #1;
            if (miso !== prev) toggles = toggles + 1;
            prev = miso;
        end

        if (toggles == 0 && miso === 1'b0)
            $display("RQUIET round=NEG-Q mode=0 seg=NEG-Q after=RELEASE toggles=0 level=0 pass=1");
        else
            $display("RQUIET round=NEG-Q mode=0 seg=NEG-Q after=RELEASE toggles=%0d level=%b pass=0",
                     toggles, miso);
        $display("QUIET-MUTANT SUMMARY toggles=%0d", toggles);
        $finish;
    end
endmodule
