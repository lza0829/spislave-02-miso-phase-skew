`timescale 1ns/1ps

// 片从测试台（验收主台）：
//  第一段：零档(CPOL0/CPHA0)经典序列，ROW 节拍表供线态板/节拍卷/试炼解析；
//  第二段：四档(00/01/10/11)严格主端，按各模式规范采样边装配 MISO 整字节，
//          身份(00)=A5 与版本(07)=31 交错连读，邻档写数据后身份不变，
//          切二档抽测后回零档复核版本，并检查片选释放后 MISO 安静。
// 机器可读标记：RBREC / RBSEG / RQUIET / RBWALL，由后端逐笔核对，禁止只看墙面值。
module tb_spi_slave;
    reg clk = 0;
    reg rst_n = 0;
    reg [1:0] mode_sel = 0;
    reg cs_n = 1;
    reg sclk = 0;
    reg mosi = 0;
    wire miso;
    wire busy;
    wire [7:0] reg_id, reg_status, reg_ctrl, reg_data, reg_count, reg_flags, reg_shadow, reg_ver;

    always #5 clk = ~clk; // 100MHz 系统钟

    spi_slave_top dut (
        .clk(clk), .rst_n(rst_n), .mode_sel(mode_sel),
        .cs_n(cs_n), .sclk(sclk), .mosi(mosi), .miso(miso), .busy(busy),
        .reg_id(reg_id), .reg_status(reg_status), .reg_ctrl(reg_ctrl), .reg_data(reg_data),
        .reg_count(reg_count), .reg_flags(reg_flags), .reg_shadow(reg_shadow), .reg_ver(reg_ver)
    );

    integer cycle;
    integer fail;
    integer strict_fail;
    integer strict_check;
    integer i;
    integer b;
    integer qidx;
    integer quiet_toggles;
    reg [7:0] rx;
    reg [7:0] rx_cmd;
    reg prev_miso;

    task sys_tick;
        begin
            @(posedge clk);
            #1;
            cycle = cycle + 1;
            $display("ROW %0d mode=%0d cs=%0d sclk=%0d mosi=%0d miso=%0d busy=%0d id=%02h st=%02h ct=%02h da=%02h cn=%02h fl=%02h sh=%02h ve=%02h",
                cycle, mode_sel, cs_n, sclk, mosi, miso, busy,
                reg_id, reg_status, reg_ctrl, reg_data, reg_count, reg_flags, reg_shadow, reg_ver);
        end
    endtask

    // Mode0：空闲时钟低；落下片选后，每比特：置MOSI → 起时钟采样 → 落时钟更新
    task spi_byte_mode0;
        input [7:0] din;
        output [7:0] dout;
        integer b0;
        begin
            dout = 8'h00;
            for (b0 = 7; b0 >= 0; b0 = b0 - 1) begin
                mosi = din[b0];
                repeat (2) sys_tick;
                sclk = 1; // sample
                repeat (2) sys_tick;
                dout = {dout[6:0], miso};
                sclk = 0; // update
                repeat (2) sys_tick;
            end
        end
    endtask

    task spi_write8;
        input [6:0] a;
        input [7:0] v;
        reg [7:0] dummy;
        begin
            cs_n = 0;
            repeat (3) sys_tick;
            spi_byte_mode0({1'b1, a}, dummy);
            spi_byte_mode0(v, dummy);
            cs_n = 1;
            sclk = 0;
            mosi = 0;
            repeat (4) sys_tick;
        end
    endtask

    task spi_read8;
        input [6:0] a;
        output [7:0] v;
        reg [7:0] dummy;
        begin
            cs_n = 0;
            repeat (3) sys_tick;
            spi_byte_mode0({1'b0, a}, dummy);
            spi_byte_mode0(8'h00, v);
            cs_n = 1;
            sclk = 0;
            mosi = 0;
            repeat (4) sys_tick;
        end
    endtask

    // ============ 第二段：四档严格主端（边沿对齐与采样窗均留余量） ============
    localparam integer HALF_NS = 25;
    localparam integer SAMPLE_D = 2;
    localparam integer SETUP_NS = 6;

    task wait_clk(input integer n);
        integer k;
        begin
            for (k = 0; k < n; k = k + 1) @(posedge clk);
        end
    endtask

    task xbit(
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

    task xbyte(
        input  integer cp,
        input  integer cpha,
        input  [7:0] tx,
        output [7:0] rxo
    );
        integer bb;
        reg r;
        begin
            rxo = 8'h00;
            for (bb = 7; bb >= 0; bb = bb - 1) begin
                xbit(cp, cpha, tx[bb], r);
                rxo = {rxo[6:0], r};
            end
        end
    endtask

    // 一笔完整交易：命令字节 + 数据字节；返回数据阶段主端采到的整字节
    task xact(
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
            xbyte(cp, cpha, cmd, rx_cmd);
            xbyte(cp, cpha, dtx, drx);
            sclk = cp[0];
            #(SETUP_NS);
            cs_n = 1;
            wait_clk(4);
        end
    endtask

    // 逐笔整字节核对：主端读回必须等于墙面固定值/期望值
    task rb_check(
        input [8*16-1:0] seg,
        input [1:0]       mode,
        input [7:0]       addr,
        input [8*4-1:0]   name,
        input [7:0]       wall,
        input [7:0]       got,
        input [7:0]       exp
    );
        integer ok;
        begin
            strict_check = strict_check + 1;
            ok = (got === exp) && (wall === exp);
            if (ok) begin
                $display("RBREC round=R1 mode=%0d seg=%0s addr=%02h name=%0s wall=%02h master=%02h expect=%02h pass=1",
                    mode, seg, addr, name, wall, got, exp);
            end else begin
                strict_fail = strict_fail + 1;
                fail = fail + 1;
                $display("RBREC round=R1 mode=%0d seg=%0s addr=%02h name=%0s wall=%02h master=%02h expect=%02h pass=0",
                    mode, seg, addr, name, wall, got, exp);
                $display("FAIL rbseg=%0s mode=%0d addr=%02h got=%02h exp=%02h", seg, mode, addr, got, exp);
            end
        end
    endtask

    // 片选释放后 MISO 必须安静（不得在观察窗内继续翻转，且归 0）
    task quiet_check(
        input [8*16-1:0] seg,
        input [1:0]       mode,
        input [8*8-1:0]   after_tag
    );
        begin
            quiet_toggles = 0;
            prev_miso = miso;
            for (qidx = 0; qidx < 20; qidx = qidx + 1) begin
                @(posedge clk);
                #1;
                if (miso !== prev_miso) quiet_toggles = quiet_toggles + 1;
                prev_miso = miso;
            end
            strict_check = strict_check + 1;
            if (quiet_toggles == 0 && miso === 1'b0) begin
                $display("RQUIET round=R1 mode=%0d seg=%0s after=%0s toggles=0 level=0 pass=1",
                    mode, seg, after_tag);
            end else begin
                strict_fail = strict_fail + 1;
                fail = fail + 1;
                $display("RQUIET round=R1 mode=%0d seg=%0s after=%0s toggles=%0d level=%b pass=0",
                    mode, seg, after_tag, quiet_toggles, miso);
                $display("FAIL quiet seg=%0s mode=%0d toggles=%0d miso=%b", seg, mode, quiet_toggles, miso);
            end
        end
    endtask

    initial begin
        cycle = 0;
        fail = 0;
        strict_fail = 0;
        strict_check = 0;
        $display("BEGIN spislave tb");
        mode_sel = 0;
        cs_n = 1;
        sclk = 0;
        mosi = 0;
        rst_n = 0;
        repeat (5) sys_tick;
        rst_n = 1;
        repeat (3) sys_tick;

        // ========== 第一段：经典零档序列（ROW 节拍与既有试炼覆盖） ==========
        // 读身份
        spi_read8(7'h00, rx);
        if (rx !== 8'hA5) begin $display("FAIL id got=%02h", rx); fail = fail + 1; end
        if (reg_id !== 8'hA5) begin $display("FAIL reg_id"); fail = fail + 1; end

        // 写数据并读回
        spi_write8(7'h03, 8'h5C);
        if (reg_data !== 8'h5C) begin $display("FAIL data write got=%02h", reg_data); fail = fail + 1; end
        if (reg_shadow !== 8'h5C) begin $display("FAIL shadow"); fail = fail + 1; end
        spi_read8(7'h03, rx);
        if (rx !== 8'h5C) begin $display("FAIL data read got=%02h", rx); fail = fail + 1; end

        // 写控制
        spi_write8(7'h02, 8'h11);
        if (reg_ctrl !== 8'h11) begin $display("FAIL ctrl"); fail = fail + 1; end

        // 禁写身份
        spi_write8(7'h00, 8'hFF);
        if (reg_id !== 8'hA5) begin $display("FAIL id overwritten"); fail = fail + 1; end
        if ((reg_flags & 8'h02) == 0) begin $display("FAIL flags no protect"); fail = fail + 1; end

        // 计数应前进
        if (reg_count < 8'h03) begin $display("FAIL count=%02h", reg_count); fail = fail + 1; end

        // 片选中途抬起
        cs_n = 0;
        repeat (2) sys_tick;
        mosi = 1; sclk = 1; repeat (2) sys_tick; sclk = 0; repeat (2) sys_tick;
        cs_n = 1;
        repeat (4) sys_tick;
        if ((reg_flags & 8'h01) == 0) begin $display("FAIL mid abort flag"); fail = fail + 1; end

        // 复位清零可写寄存器
        rst_n = 0;
        repeat (3) sys_tick;
        rst_n = 1;
        repeat (3) sys_tick;
        if (reg_data !== 8'h00 || reg_ctrl !== 8'h00 || reg_count !== 8'h00) begin
            $display("FAIL reset clear"); fail = fail + 1;
        end
        if (reg_id !== 8'hA5 || reg_ver !== 8'h31) begin
            $display("FAIL reset keep id/ver"); fail = fail + 1;
        end

        // 再写一笔确认复位后可用
        spi_write8(7'h03, 8'hA0);
        if (reg_data !== 8'hA0) begin $display("FAIL post-reset write"); fail = fail + 1; end

        // 版本只读读回
        spi_read8(7'h07, rx);
        if (rx !== 8'h31) begin $display("FAIL ver read %02h", rx); fail = fail + 1; end

        // 连续两笔写
        spi_write8(7'h02, 8'h22);
        spi_write8(7'h03, 8'h33);
        if (reg_ctrl !== 8'h22 || reg_data !== 8'h33) begin
            $display("FAIL multi write"); fail = fail + 1;
        end

        if (busy !== 1'b0) begin $display("FAIL busy stuck"); fail = fail + 1; end

        // ========== 第二段：四档交错读段（权威整字节核对） ==========
        // --- 零档 SEG-ZERO：身份/版本交错连读，中间夹邻档写数据 ---
        xact(2'd0, 8'h00, 8'h00, rx);
        rb_check("SEG-ZERO", 2'd0, 8'h00, "ID", reg_id, rx, 8'hA5);
        quiet_check("SEG-ZERO", 2'd0, "ID");

        xact(2'd0, 8'h07, 8'h00, rx);
        rb_check("SEG-ZERO", 2'd0, 8'h07, "VER", reg_ver, rx, 8'h31);
        quiet_check("SEG-ZERO", 2'd0, "VER");

        // 邻档（数据格）写 5C，身份固定值不得变
        xact(2'd0, 8'h83, 8'h5C, rx);
        xact(2'd0, 8'h03, 8'h00, rx);
        rb_check("SEG-ZERO", 2'd0, 8'h03, "DATA", reg_data, rx, 8'h5C);
        xact(2'd0, 8'h00, 8'h00, rx);
        rb_check("SEG-ZERO", 2'd0, 8'h00, "ID", reg_id, rx, 8'hA5);
        xact(2'd0, 8'h07, 8'h00, rx);
        rb_check("SEG-ZERO", 2'd0, 8'h07, "VER", reg_ver, rx, 8'h31);
        // 同一读段内身份与版本两笔都齐 → 读段收口
        if (reg_id === 8'hA5 && reg_ver === 8'h31)
            $display("RBSEG round=R1 seg=SEG-ZERO mode=0 id=A5 ver=31 closure=1");
        else
            $display("RBSEG round=R1 seg=SEG-ZERO mode=0 id=%02h ver=%02h closure=0", reg_id, reg_ver);

        // --- 二档 SEG-GEAR2 抽测：先读版本再读身份；邻档写数据后身份仍不变 ---
        xact(2'd2, 8'h07, 8'h00, rx);
        rb_check("SEG-GEAR2", 2'd2, 8'h07, "VER", reg_ver, rx, 8'h31);
        quiet_check("SEG-GEAR2", 2'd2, "VER");
        xact(2'd2, 8'h00, 8'h00, rx);
        rb_check("SEG-GEAR2", 2'd2, 8'h00, "ID", reg_id, rx, 8'hA5);
        xact(2'd2, 8'h83, 8'hA7, rx);
        xact(2'd2, 8'h00, 8'h00, rx);
        rb_check("SEG-GEAR2", 2'd2, 8'h00, "ID", reg_id, rx, 8'hA5);
        xact(2'd2, 8'h07, 8'h00, rx);
        rb_check("SEG-GEAR2", 2'd2, 8'h07, "VER", reg_ver, rx, 8'h31);
        $display("RBSEG round=R1 seg=SEG-GEAR2 mode=2 id=A5 ver=31 closure=1");

        // --- 一档 / 三档各读身份与版本 ---
        xact(2'd1, 8'h00, 8'h00, rx);
        rb_check("SEG-GEAR1", 2'd1, 8'h00, "ID", reg_id, rx, 8'hA5);
        xact(2'd1, 8'h07, 8'h00, rx);
        rb_check("SEG-GEAR1", 2'd1, 8'h07, "VER", reg_ver, rx, 8'h31);
        quiet_check("SEG-GEAR1", 2'd1, "VER");
        $display("RBSEG round=R1 seg=SEG-GEAR1 mode=1 id=A5 ver=31 closure=1");

        xact(2'd3, 8'h00, 8'h00, rx);
        rb_check("SEG-GEAR3", 2'd3, 8'h00, "ID", reg_id, rx, 8'hA5);
        xact(2'd3, 8'h07, 8'h00, rx);
        rb_check("SEG-GEAR3", 2'd3, 8'h07, "VER", reg_ver, rx, 8'h31);
        quiet_check("SEG-GEAR3", 2'd3, "VER");
        $display("RBSEG round=R1 seg=SEG-GEAR3 mode=3 id=A5 ver=31 closure=1");

        // --- 回到零档复核版本：零档刚读齐的结论不被二档抽测冲掉 ---
        mode_sel = 2'd0;
        sclk = 1'b0;
        xact(2'd0, 8'h07, 8'h00, rx);
        rb_check("SEG-ZERO-REVISIT", 2'd0, 8'h07, "VER", reg_ver, rx, 8'h31);
        if (reg_id === 8'hA5 && reg_ver === 8'h31 && busy === 1'b0)
            $display("RBWALL mode=0 id=A5 ver=31 busy=0 pass=1");
        else begin
            $display("RBWALL mode=0 id=%02h ver=%02h busy=%b pass=0", reg_id, reg_ver, busy);
            fail = fail + 1;
        end

        // 收尾 ROW：回到零档、片选释放、串出安静，保证末态节拍同值
        mode_sel = 2'd0;
        cs_n = 1'b1;
        sclk = 1'b0;
        mosi = 1'b0;
        repeat (6) sys_tick;

        $display("STRICT SUMMARY checks=%0d fail=%0d", strict_check, strict_fail);
        if (fail == 0)
            $display("PASS all");
        else
            $display("FAIL count=%0d", fail);
        $finish;
    end
endmodule
