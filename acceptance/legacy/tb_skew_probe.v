`timescale 1ns/1ps
// 严格四档 SPI 主端自检：按 CPOL/CPHA 的规范采样边装配 MISO 整字节，
// 交错读身份(00)/版本(07)，邻档写数据，切换二档抽测，释放后查安静。
module tb_strict;
    reg clk = 0;
    always #5 clk = ~clk; // 100MHz

    reg rst_n = 0;
    reg [1:0] mode_sel = 0;
    reg cs_n = 1;
    reg sclk = 0;
    reg mosi = 0;
    wire miso;
    wire busy;
    wire [7:0] reg_id, reg_status, reg_ctrl, reg_data, reg_count, reg_flags, reg_shadow, reg_ver;

    spi_slave_top dut (
        .clk(clk), .rst_n(rst_n), .mode_sel(mode_sel),
        .cs_n(cs_n), .sclk(sclk), .mosi(mosi), .miso(miso), .busy(busy),
        .reg_id(reg_id), .reg_status(reg_status), .reg_ctrl(reg_ctrl), .reg_data(reg_data),
        .reg_count(reg_count), .reg_flags(reg_flags), .reg_shadow(reg_shadow), .reg_ver(reg_ver)
    );

    integer total_fail;
    integer total_check;
    integer quiet_toggles;
    integer qidx;
    reg [7:0] rx_cmd;
    reg [7:0] rx_data;

    // 半周期与采样延迟（ns）。留出系统钟域边沿检测余量。
    localparam integer HALF_NS = 25;
    localparam integer SAMPLE_D = 2;
    localparam integer SETUP_NS = 6;

    task wait_clk(input integer n);
        integer k;
        begin
            for (k = 0; k < n; k = k + 1) @(posedge clk);
        end
    endtask

    // 单比特：按模式产生两边沿，并在规范采样边后采 MISO
    task automatic xfer_bit(
        input  integer cp,
        input  integer cpha,
        input  integer mbit,
        output reg    rbit
    );
        begin
            mosi = mbit[0];
            #(SETUP_NS);
            if (cpha == 0) begin
                // 采样边 = 第一边（cp->~cp）
                sclk = ~cp[0];
                #(SAMPLE_D);
                rbit = miso;
                #(HALF_NS - SAMPLE_D);
                sclk = cp[0]; // 更新边 = 第二边
                #(HALF_NS);
            end else begin
                // 更新边 = 第一边；采样边 = 第二边（~cp->cp）
                sclk = ~cp[0];
                #(HALF_NS);
                sclk = cp[0];
                #(SAMPLE_D);
                rbit = miso;
                #(HALF_NS - SAMPLE_D);
            end
        end
    endtask

    task xfer_byte(
        input  integer cp,
        input  integer cpha,
        input  [7:0] tx,
        output [7:0] rx
    );
        integer b;
        reg r;
        begin
            rx = 8'h00;
            for (b = 7; b >= 0; b = b - 1) begin
                xfer_bit(cp, cpha, tx[b], r);
                rx = {rx[6:0], r};
            end
        end
    endtask

    // 一笔完整交易：命令字节 + 数据字节；返回数据阶段主端采到的整字节
    task spi_xact(
        input  [1:0] mode,
        input  [7:0] cmd,
        input  [7:0] dtx,
        output [7:0] drx
    );
        integer cp, cpha;
        begin
            cp = mode[1];
            cpha = mode[0];
            mode_sel = mode;
            sclk = cp[0]; // 空闲电平 = CPOL
            cs_n = 1;
            wait_clk(2);
            cs_n = 0;
            wait_clk(3);
            xfer_byte(cp, cpha, cmd, rx_cmd);
            xfer_byte(cp, cpha, dtx, drx);
            // 末位后保证停在空闲电平
            sclk = cp[0];
            #(SETUP_NS);
            cs_n = 1;
            wait_clk(4);
        end
    endtask

    task check_byte(
        input [127:0] tag,
        input [7:0] got,
        input [7:0] exp
    );
        begin
            total_check = total_check + 1;
            if (got === exp) begin
                $display("READBACK OK  %0s mode=%0d got=%02h exp=%02h", tag, mode_sel, got, exp);
            end else begin
                total_fail = total_fail + 1;
                $display("READBACK BAD %0s mode=%0d got=%02h exp=%02h (错位)", tag, mode_sel, got, exp);
            end
        end
    endtask

    // 片选释放后 MISO 必须安静：观察若干系统钟与 SCLK 静止期
    task check_quiet(input [127:0] tag);
        reg prev;
        begin
            quiet_toggles = 0;
            prev = miso;
            for (qidx = 0; qidx < 20; qidx = qidx + 1) begin
                @(posedge clk);
                #1;
                if (miso !== prev) quiet_toggles = quiet_toggles + 1;
                prev = miso;
            end
            total_check = total_check + 1;
            if (quiet_toggles == 0 && miso === 1'b0)
                $display("QUIET OK     %0s mode=%0d miso=%b toggles=%0d", tag, mode_sel, miso, quiet_toggles);
            else begin
                total_fail = total_fail + 1;
                $display("QUIET BAD    %0s mode=%0d miso=%b toggles=%0d", tag, mode_sel, miso, quiet_toggles);
            end
        end
    endtask

    initial begin
        total_fail = 0;
        total_check = 0;
        $display("BEGIN strict tb");
        mode_sel = 0; sclk = 0; cs_n = 1; mosi = 0;
        rst_n = 0;
        repeat (6) @(posedge clk);
        rst_n = 1;
        repeat (4) @(posedge clk);

        // ===== 零档 mode00：身份与版本交错读，中间夹邻档写数据 =====
        spi_xact(2'd0, 8'h00, 8'h00, rx_data);            // 读身份 00
        check_byte("ID-zero-first", rx_data, 8'hA5);
        check_quiet("after-id0");

        spi_xact(2'd0, 8'h83, 8'h5C, rx_data);            // 写数据格 addr3 = 5C
        // 写交易数据阶段 MISO 无意义；再读回数据
        spi_xact(2'd0, 8'h03, 8'h00, rx_data);            // 读数据 03
        check_byte("DATA-zero", rx_data, 8'h5C);

        spi_xact(2'd0, 8'h07, 8'h00, rx_data);            // 读版本 07
        check_byte("VER-zero", rx_data, 8'h31);
        check_quiet("after-ver0");

        // 身份/版本再交错一轮（同一读段两笔都要齐）
        spi_xact(2'd0, 8'h00, 8'h00, rx_data);
        check_byte("ID-zero-again", rx_data, 8'hA5);
        spi_xact(2'd0, 8'h07, 8'h00, rx_data);
        check_byte("VER-zero-again", rx_data, 8'h31);

        // 禁写身份：写 addr0=FF，墙面身份仍 A5，主端随后读身份仍 A5
        spi_xact(2'd0, 8'h80, 8'hFF, rx_data);
        if (reg_id !== 8'hA5) begin total_fail++; $display("WALL BAD id=%02h", reg_id); end
        spi_xact(2'd0, 8'h00, 8'h00, rx_data);
        check_byte("ID-after-protect-write", rx_data, 8'hA5);

        // ===== 切二档 mode10（CPOL1/CPHA0）抽测：零档版本结论不得被冲掉 =====
        spi_xact(2'd2, 8'h07, 8'h00, rx_data);            // 二档读版本
        check_byte("VER-gear2", rx_data, 8'h31);
        check_quiet("after-ver2");
        spi_xact(2'd2, 8'h00, 8'h00, rx_data);            // 二档读身份
        check_byte("ID-gear2", rx_data, 8'hA5);
        // 二档邻档写数据，身份固定值不变
        spi_xact(2'd2, 8'h83, 8'hA7, rx_data);
        spi_xact(2'd2, 8'h00, 8'h00, rx_data);
        check_byte("ID-gear2-after-neighbor-write", rx_data, 8'hA5);
        spi_xact(2'd2, 8'h07, 8'h00, rx_data);
        check_byte("VER-gear2-after-write", rx_data, 8'h31);

        // ===== 一档 mode01 与三档 mode11 各读身份/版本 =====
        spi_xact(2'd1, 8'h00, 8'h00, rx_data);
        check_byte("ID-gear1", rx_data, 8'hA5);
        spi_xact(2'd1, 8'h07, 8'h00, rx_data);
        check_byte("VER-gear1", rx_data, 8'h31);
        check_quiet("after-ver1");

        spi_xact(2'd3, 8'h00, 8'h00, rx_data);
        check_byte("ID-gear3", rx_data, 8'hA5);
        spi_xact(2'd3, 8'h07, 8'h00, rx_data);
        check_byte("VER-gear3", rx_data, 8'h31);
        check_quiet("after-ver3");

        // 回到零档再读版本：零档结论仍在（各实例寄存器独立）
        spi_xact(2'd0, 8'h07, 8'h00, rx_data);
        check_byte("VER-zero-revisit", rx_data, 8'h31);
        if (reg_ver !== 8'h31 || reg_id !== 8'hA5) begin
            total_fail++;
            $display("WALL BAD final id=%02h ver=%02h", reg_id, reg_ver);
        end else
            $display("WALL OK final id=%02h ver=%02h", reg_id, reg_ver);

        $display("STRICT SUMMARY checks=%0d fail=%0d", total_check, total_fail);
        if (total_fail == 0) $display("STRICT PASS all");
        else $display("STRICT FAIL count=%0d", total_fail);
        $finish;
    end
endmodule
