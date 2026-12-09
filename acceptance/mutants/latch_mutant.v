module latch_mutant(
    input wire clk, input wire d, input wire en, output reg q
);
    reg hold;
    always @(*) begin
        if (en) hold = d;   // 缺 else：推断锁存
    end
    always @(posedge clk) q <= hold;
endmodule
